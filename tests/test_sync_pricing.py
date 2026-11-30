import os
import sqlite3
import tempfile
import unittest

import history
from collectors import sync_pricing


class TestSyncPricing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        self.db_path = tmp.name
        history.ensure_schema(self.db_path)

    def tearDown(self):
        os.unlink(self.db_path)

    def test_write_upserts_snapshot_into_pricing_table(self):
        sync_pricing.write(db_path=self.db_path)

        import sqlite3
        con = sqlite3.connect(self.db_path)
        cur = con.cursor()
        cur.execute("SELECT COUNT(*) FROM pricing")
        count = cur.fetchone()[0]
        con.close()
        self.assertEqual(count, len(sync_pricing.SNAPSHOT))

    def test_check_returns_true_when_table_matches_snapshot(self):
        sync_pricing.write(db_path=self.db_path)
        self.assertTrue(sync_pricing.check(db_path=self.db_path))

    def test_check_returns_false_when_table_is_stale(self):
        # La tabla arranca vacía (sin sync_pricing.write), así que difiere del SNAPSHOT.
        self.assertFalse(sync_pricing.check(db_path=self.db_path))


class TestSyncPricingOnline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        self.db_path = tmp.name
        history.ensure_schema(self.db_path)
        with open(os.path.join(os.path.dirname(__file__), "fixtures", "pricing_official_base.html"),
                  encoding="utf-8") as fh:
            self.page = fh.read()

    def tearDown(self):
        os.unlink(self.db_path)

    def _rows(self):
        con = sqlite3.connect(self.db_path)
        rows = {r[0]: r[1:] for r in con.execute(
            "SELECT model, input, output, cache_read, cache_write, long_threshold, updated_at FROM pricing")}
        con.close()
        return rows

    def _set_input(self, model, value):
        con = sqlite3.connect(self.db_path)
        con.execute("UPDATE pricing SET input = ? WHERE model = ?", (value, model))
        con.commit()
        con.close()

    def test_adds_new_models_from_the_official_page(self):
        sync_pricing.write(db_path=self.db_path)
        code, lines = sync_pricing.run_online(db_path=self.db_path, write_changes=True,
                                              fetch=lambda: self.page)
        self.assertEqual(code, 0)
        self.assertIn("+ claude-fable-5-2 (nuevo)", lines)
        self.assertIn("claude-fable-5-2", self._rows())
        # Las filas del SNAPSHOT no cambian al añadir modelos nuevos.
        self.assertTrue(sync_pricing.check(db_path=self.db_path))

    def test_corrects_a_changed_rate(self):
        sync_pricing.write(db_path=self.db_path)
        self._set_input("claude-sonnet-5", 1.5)  # la página dice 2
        code, lines = sync_pricing.run_online(db_path=self.db_path, write_changes=True,
                                              fetch=lambda: self.page)
        self.assertEqual(code, 0)
        self.assertIn("~ claude-sonnet-5 (precio distinto)", lines)
        self.assertEqual(self._rows()["claude-sonnet-5"][0], 2.0)

    def test_dry_run_changes_nothing(self):
        sync_pricing.write(db_path=self.db_path)
        before = self._rows()
        code, lines = sync_pricing.run_online(db_path=self.db_path, write_changes=False,
                                              fetch=lambda: self.page)
        self.assertEqual(code, 0)
        self.assertIn("Dry-run: usa --write para aplicar.", lines)
        self.assertEqual(self._rows(), before)

    def test_network_failure_changes_nothing(self):
        sync_pricing.write(db_path=self.db_path)
        before = self._rows()

        def offline():
            raise OSError("sin red")

        code, lines = sync_pricing.run_online(db_path=self.db_path, write_changes=True, fetch=offline)
        self.assertEqual(code, sync_pricing.EXIT_FETCH_ERROR)
        self.assertIn("No se actualizó nada: sin red", lines)
        self.assertEqual(self._rows(), before)

    def test_unparseable_page_changes_nothing(self):
        sync_pricing.write(db_path=self.db_path)
        before = self._rows()
        code, _ = sync_pricing.run_online(db_path=self.db_path, write_changes=True,
                                          fetch=lambda: "<html>página de mantenimiento</html>")
        self.assertEqual(code, sync_pricing.EXIT_FETCH_ERROR)
        self.assertEqual(self._rows(), before)

    def test_implausible_jump_is_refused_and_nothing_is_written(self):
        sync_pricing.write(db_path=self.db_path)
        self._set_input("claude-sonnet-5", 0.001)  # 2000 veces menos que la página
        before = self._rows()
        code, lines = sync_pricing.run_online(db_path=self.db_path, write_changes=True,
                                              fetch=lambda: self.page)
        self.assertEqual(code, sync_pricing.EXIT_IMPLAUSIBLE)
        self.assertTrue(any("claude-sonnet-5: input" in line for line in lines))
        self.assertEqual(self._rows(), before)

    def test_never_deletes_rows_missing_from_the_page(self):
        sync_pricing.write(db_path=self.db_path)
        code, _ = sync_pricing.run_online(db_path=self.db_path, write_changes=True,
                                          fetch=lambda: self.page)
        self.assertEqual(code, 0)
        rows = self._rows()
        self.assertIn("gpt-5.5", rows)          # otro proveedor, no está en la página
        self.assertIn("claude-sonnet-5", rows)


if __name__ == "__main__":
    unittest.main()
