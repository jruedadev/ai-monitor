import os
import tempfile
import unittest
from collectors import pricing


class TestPricing(unittest.TestCase):
    def setUp(self):
        # Base temporal: no leer ni escribir el history.db real del usuario.
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        self.db_path = tmp.name

    def tearDown(self):
        os.unlink(self.db_path)

    def test_known_model_computes_cost(self):
        cost = pricing.cost_of(
            input_tokens=1_000_000, output_tokens=1_000_000,
            cache_read_tokens=0, cache_write_tokens=0,
            model="claude-sonnet-5", db_path=self.db_path,
        )
        # Tarifa oficial vigente de claude-sonnet-5: 2 entrada + 10 salida (USD/MTok).
        self.assertAlmostEqual(cost, 2.0 + 10.0)

    def test_unknown_model_returns_none(self):
        cost = pricing.cost_of(
            input_tokens=1000, output_tokens=1000,
            cache_read_tokens=0, cache_write_tokens=0,
            model="some-brand-new-model-nobody-mapped-yet",
        )
        self.assertIsNone(cost)

    def test_none_model_returns_none(self):
        cost = pricing.cost_of(
            input_tokens=1000, output_tokens=1000,
            cache_read_tokens=0, cache_write_tokens=0,
            model=None,
        )
        self.assertIsNone(cost)

    def test_partial_model_name_match(self):
        # Codex/OpenAI model ids often carry suffixes; substring match must work
        cost = pricing.cost_of(
            input_tokens=1_000_000, output_tokens=0,
            cache_read_tokens=0, cache_write_tokens=0,
            model="gpt-5.5-fast",
        )
        self.assertIsNotNone(cost)


class TestPricingFromSQLite(unittest.TestCase):
    # NOTA: adaptado a la firma real de cost_of() en este repo
    # (input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, model),
    # no a la firma hipotética cost_of(model, usage) del brief de Task 13.
    # Se agrega `db_path` como kwarg final opcional, preservando compatibilidad
    # con los call sites existentes en claude_code.py/codex.py.
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        self.db_path = tmp.name

    def tearDown(self):
        os.unlink(self.db_path)

    def test_bootstraps_default_snapshot_on_first_use(self):
        cost = pricing.cost_of(
            input_tokens=1_000_000, output_tokens=0,
            cache_read_tokens=0, cache_write_tokens=0,
            model="claude-sonnet-5",
            db_path=self.db_path,
        )
        self.assertIsNotNone(cost)

    def test_unmapped_model_returns_none(self):
        cost = pricing.cost_of(
            input_tokens=100, output_tokens=0,
            cache_read_tokens=0, cache_write_tokens=0,
            model="totally-unknown-model-xyz",
            db_path=self.db_path,
        )
        self.assertIsNone(cost)


class TestPricingTiersAndMatching(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        self.db_path = tmp.name

    def tearDown(self):
        os.unlink(self.db_path)

    def _cost(self, inp=0, out=0, cr=0, cw=0, model="claude-haiku-5-5"):
        return pricing.cost_of(inp, out, cr, cw, model, db_path=self.db_path)

    def test_longest_key_wins_for_sonnet_5_5(self):
        # "claude-sonnet-5" es subcadena de "claude-sonnet-5-5"; debe ganar la clave larga.
        self.assertAlmostEqual(self._cost(inp=1_000_000, model="claude-sonnet-5-5"), 2.0)
        self.assertAlmostEqual(self._cost(cr=1_000_000, model="claude-sonnet-5-5"), 0.1)

    def test_longest_key_wins_for_codex_mini(self):
        # "gpt-5.5" es subcadena de "gpt-5.5-mini"; no debe cobrarse a tarifa de gpt-5.5.
        self.assertAlmostEqual(self._cost(inp=1_000_000, model="gpt-5.5-mini"), 0.5)

    def test_openai_rates_match_official_docs(self):
        # Verificado en developers.openai.com/api/docs/models (2026-12-27).
        self.assertAlmostEqual(self._cost(inp=1_000_000, model="gpt-5.5"), 5.0)
        self.assertAlmostEqual(self._cost(out=1_000_000, model="gpt-5.5"), 30.0)
        self.assertAlmostEqual(self._cost(out=1_000_000, model="gpt-5.6-terra"), 12.0)

    def test_gemini_rates_for_agy_ids(self):
        # aistudio.google.com/docs/pricing (consultado 2026-12-26), tarifa estándar.
        self.assertAlmostEqual(self._cost(inp=1_000_000, model="gemini-helium"), 1.5)
        self.assertAlmostEqual(self._cost(out=1_000_000, model="gemini-4-hydrogen"), 7.5)
        self.assertAlmostEqual(self._cost(out=1_000_000, model="gemini-4-neon"), 15.0)
        self.assertAlmostEqual(self._cost(cr=1_000_000, model="gemini-4-carbon"), 0.2)

    def test_haiku_base_rate_at_or_below_threshold(self):
        self.assertAlmostEqual(self._cost(inp=100_000), 100_000 * 0.1 / 1_000_000)

    def test_haiku_long_rate_above_threshold(self):
        self.assertAlmostEqual(self._cost(inp=100_001), 100_001 * 0.5 / 1_000_000)

    def test_cache_reads_count_toward_prompt_length(self):
        # 50k de input + 60k de cache read = prompt de 110k: tramo alto para ambos.
        expected = (50_000 * 0.5 + 60_000 * 0.05) / 1_000_000
        self.assertAlmostEqual(self._cost(inp=50_000, cr=60_000), expected)

    def test_models_without_tier_ignore_prompt_length(self):
        self.assertAlmostEqual(self._cost(inp=500_000, model="claude-sonnet-5-5"), 500_000 * 2.0 / 1_000_000)


class TestPricingSchemaMigration(unittest.TestCase):
    def test_ensure_schema_adds_tier_columns_and_keeps_rows(self):
        import sqlite3
        import history

        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        try:
            con = sqlite3.connect(tmp.name)
            con.execute(
                "CREATE TABLE pricing (model TEXT PRIMARY KEY, input REAL, output REAL, "
                "cache_read REAL, cache_write REAL, updated_at TEXT NOT NULL)"
            )
            con.execute(
                "INSERT INTO pricing VALUES ('claude-sonnet-5', 3, 15, 0.3, 3.75, '2026-09-03')"
            )
            con.commit()
            con.close()

            history.ensure_schema(tmp.name)
            history.ensure_schema(tmp.name)  # idempotente

            con = sqlite3.connect(tmp.name)
            cols = {r[1] for r in con.execute("PRAGMA table_info(pricing)")}
            row = con.execute("SELECT input, long_threshold FROM pricing WHERE model='claude-sonnet-5'").fetchone()
            con.close()
            self.assertTrue({"long_threshold", "input_long", "output_long",
                             "cache_read_long", "cache_write_long"} <= cols)
            self.assertEqual(row, (3, None))
        finally:
            os.unlink(tmp.name)


if __name__ == "__main__":
    unittest.main()
