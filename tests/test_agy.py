import json
import os
import sqlite3
import tempfile
import unittest

from collectors import agy, pricing

SUMMARIES_SCHEMA = """
CREATE TABLE conversation_summaries (
    conversation_id TEXT, title TEXT, workspace_uris TEXT, parent_conversation_id TEXT
);
"""


def _planner(input_tokens, output_tokens, cache_read=0, model="gemini-helium-medium",
             created_at="2026-12-27T00:56:27Z"):
    return {
        "type": "PLANNER_RESPONSE", "step_index": 1, "source": "MODEL", "status": "DONE",
        "model": model, "input_tokens": input_tokens, "output_tokens": output_tokens,
        "cache_read_tokens": cache_read, "created_at": created_at,
    }


class AgyFixture:
    """Construye un directorio ~/.gemini/antigravity-cli sintético."""

    def __init__(self, root):
        self.base = os.path.join(root, "antigravity-cli")
        os.makedirs(self.base)
        self.db_path = os.path.join(root, "history.db")
        self.summaries = os.path.join(self.base, "conversation_summaries.db")
        con = sqlite3.connect(self.summaries)
        con.execute(SUMMARIES_SCHEMA)
        con.commit()
        con.close()

    def add_summary(self, conv_id, title="", workspace_uris=None, parent=None):
        con = sqlite3.connect(self.summaries)
        con.execute(
            "INSERT INTO conversation_summaries VALUES (?,?,?,?)",
            (conv_id, title, json.dumps(workspace_uris) if workspace_uris is not None else None, parent),
        )
        con.commit()
        con.close()

    def add_transcript(self, conv_id, lines):
        d = os.path.join(self.base, "brain", conv_id, ".system_generated", "logs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "transcript.jsonl"), "w", encoding="utf-8") as f:
            for line in lines:
                f.write(line if isinstance(line, str) else json.dumps(line))
                f.write("\n")

    def add_history(self, entries):
        with open(os.path.join(self.base, "history.jsonl"), "w", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")


class TestAgyCollector(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = AgyFixture(self.tmp.name)
        pricing.reset_cache()

    def tearDown(self):
        pricing.reset_cache()
        self.tmp.cleanup()

    def collect(self):
        return agy.collect(base_dir=self.fx.base, db_path=self.fx.db_path)

    def test_totals_and_project_from_summaries(self):
        # Caso 1: dos pasos con caché, proyecto desde workspace_uris.
        self.fx.add_summary("c1", "Titulo", ["file:///home/x/proyecto-a"])
        self.fx.add_transcript("c1", [
            _planner(100, 10, cache_read=0),
            _planner(200, 20, cache_read=50, created_at="2026-12-27T01:00:00Z"),
        ])
        data = self.collect()
        proj = data["/home/x/proyecto-a"]
        self.assertEqual(proj["input"], 300)
        self.assertEqual(proj["output"], 30)
        self.assertEqual(proj["cache_read"], 50)
        self.assertEqual(proj["cache_write"], 0)
        self.assertEqual(proj["total_tokens"], 380)
        self.assertEqual(proj["messages"], 2)
        self.assertEqual(proj["session_count"], 1)
        self.assertEqual(proj["by_day"]["2026-12-27"]["tokens"], 380)
        self.assertEqual(proj["sessions_detail"][0]["title"], "Titulo")
        self.assertEqual(proj["sessions_detail"][0]["first_ts"], "2026-12-27T00:56:27Z")
        self.assertEqual(proj["sessions_detail"][0]["last_ts"], "2026-12-27T01:00:00Z")

    def test_cost_uses_official_rates_and_strips_effort_suffix(self):
        # gemini-helium-medium y gemini-helium-xhigh cobran la misma tarifa que gemini-helium.
        # 300 x 1.50 + 30 x 7.50 + 50 x 0.075 por millón = 0.00067875 -> 0.0007
        self.fx.add_summary("c1", "", ["file:///home/x/proyecto-a"])
        self.fx.add_transcript("c1", [
            _planner(100, 10, cache_read=0),
            _planner(200, 20, cache_read=50, model="gemini-helium-xhigh"),
        ])
        proj = self.collect()["/home/x/proyecto-a"]
        self.assertAlmostEqual(proj["cost"], 0.0007, places=4)
        self.assertFalse(proj["cost_incomplete"])

    def test_unpriced_models_mark_cost_incomplete(self):
        self.fx.add_summary("c1", "", ["file:///home/x/proyecto-a"])
        self.fx.add_transcript("c1", [
            _planner(100, 10, model="gemini-4-hydrogen-tiered-high"),
            _planner(100, 10, model="gemini-4-argon-medium"),
        ])
        proj = self.collect()["/home/x/proyecto-a"]
        self.assertEqual(proj["cost"], 0.0)
        self.assertTrue(proj["cost_incomplete"])

    def test_incomplete_and_corrupt_rows_are_skipped(self):
        # Caso 2: fila sin output_tokens y línea JSON corrupta.
        self.fx.add_summary("c1", "", ["file:///home/x/proyecto-a"])
        incomplete = _planner(100, 10)
        del incomplete["output_tokens"]
        self.fx.add_transcript("c1", [
            _planner(100, 10),
            incomplete,
            "{esto no es json",
        ])
        proj = self.collect()["/home/x/proyecto-a"]
        self.assertEqual(proj["messages"], 1)
        self.assertEqual(proj["input"], 100)

    def test_project_from_history_when_summary_lacks_workspace(self):
        # Caso 3: sin workspace_uris, usa history.jsonl por conversationId.
        self.fx.add_summary("c2", "", None)
        self.fx.add_transcript("c2", [_planner(10, 5)])
        self.fx.add_history([
            {"display": "hola", "timestamp": 1, "workspace": "/home/x/otro", "conversationId": "c2"},
            {"display": "adios", "timestamp": 2, "workspace": "/home/x/mio", "conversationId": "c2"},
        ])
        data = self.collect()
        self.assertIn("/home/x/mio", data)
        self.assertNotIn("/home/x/otro", data)

    def test_unknown_project_when_no_source_knows_workspace(self):
        # Caso 4: ni summary ni history.
        self.fx.add_transcript("c3", [_planner(10, 5)])
        data = self.collect()
        self.assertIn("unknown", data)
        self.assertEqual(data["unknown"]["input"], 10)

    def test_missing_base_dir_returns_empty(self):
        # Caso 5.
        data = agy.collect(base_dir=os.path.join(self.tmp.name, "no-existe"), db_path=self.fx.db_path)
        self.assertEqual(data, {})

    def test_corrupt_summaries_db_falls_back(self):
        # Caso 6: summaries ilegible; los tokens siguen y el proyecto cae a unknown.
        with open(self.fx.summaries, "wb") as f:
            f.write(os.urandom(512))
        self.fx.add_transcript("c4", [_planner(10, 5)])
        data = self.collect()
        self.assertEqual(data["unknown"]["input"], 10)

    def test_urlencoded_workspace_is_decoded(self):
        # Caso 1b: espacios codificados como %20.
        self.fx.add_summary("c5", "", ["file:///home/x/mi%20proyecto"])
        self.fx.add_transcript("c5", [_planner(10, 5)])
        self.assertIn("/home/x/mi proyecto", self.collect())

    def test_read_only_and_no_new_files(self):
        # Caso 7: las bases se abren en modo solo lectura y el colector no crea archivos.
        self.fx.add_summary("c6", "", ["file:///home/x/p"])
        self.fx.add_transcript("c6", [_planner(10, 5)])
        before = sorted(os.path.relpath(os.path.join(r, f), self.fx.base)
                        for r, _, files in os.walk(self.fx.base) for f in files)
        self.collect()
        after = sorted(os.path.relpath(os.path.join(r, f), self.fx.base)
                       for r, _, files in os.walk(self.fx.base) for f in files)
        self.assertEqual(before, after)

        con = sqlite3.connect(f"file:{self.fx.summaries}?mode=ro", uri=True)
        with self.assertRaises(sqlite3.OperationalError):
            con.execute("INSERT INTO conversation_summaries VALUES ('x','x','x','x')")
        con.close()


if __name__ == "__main__":
    unittest.main()
