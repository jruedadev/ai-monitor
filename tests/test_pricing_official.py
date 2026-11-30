import os
import unittest

from collectors import pricing_official
from collectors.pricing_official import ParseError, parse_official_pricing

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "pricing_official_base.html")


def _fixture_page():
    with open(FIXTURE, encoding="utf-8") as fh:
        return fh.read()


def _table(rows):
    head = "<table><tr><th>Model</th><th>Base tokens</th><th>Prompt caching</th></tr>"
    body = "".join(
        "<tr><td>Claude %s</td>%s</tr>" % (name, "".join("<td>$%s / MTok</td>" % p for p in prices))
        for name, prices in rows
    )
    return "<html><body>%s%s</table></body></html>" % (head, body)


TEN_MODELS = [
    ("Opus 4", [15, 75, 18.75, 30, 1.5]),
    ("Opus 4.1", [15, 75, 18.75, 30, 1.5]),
    ("Opus 4.5", [5, 25, 6.25, 10, 0.5]),
    ("Opus 4.6", [5, 25, 6.25, 10, 0.5]),
    ("Opus 4.7", [5, 25, 6.25, 10, 0.5]),
    ("Opus 4.8", [5, 25, 6.25, 10, 0.5]),
    ("Sonnet 4", [3, 15, 3.75, 6, 0.3]),
    ("Sonnet 4.5", [3, 15, 3.75, 6, 0.3]),
    ("Sonnet 4.6", [3, 15, 3.75, 6, 0.3]),
    ("Haiku 4.5", [1, 5, 1.25, 2, 0.1]),
]


class TestParseOfficialPricing(unittest.TestCase):
    def test_fixture_yields_every_model_in_base_table(self):
        rates = parse_official_pricing(_fixture_page())
        self.assertEqual(len(rates), 21)
        self.assertIn("claude-fable-5-2", rates)
        self.assertIn("claude-haiku-4-5", rates)

    def test_columns_map_to_input_output_5m_write_and_hits(self):
        rates = parse_official_pricing(_fixture_page())
        self.assertEqual(rates["claude-fable-5-2"],
                         {"input": 8.0, "output": 40.0, "cache_write": 10.0, "cache_read": 0.2})

    def test_haiku_55_keeps_long_prompt_tier_from_ten_prices(self):
        haiku = parse_official_pricing(_fixture_page())["claude-haiku-5-5"]
        self.assertEqual(haiku["input"], 0.1)
        self.assertEqual(haiku["cache_read"], 0.01)
        self.assertEqual(haiku["long"], {
            "threshold": 100000, "input": 0.5, "output": 2.5,
            "cache_write": 0.625, "cache_read": 0.05,
        })

    def test_table_without_base_headers_is_rejected(self):
        page = "<html><body><table><tr><th>Model</th><th>Batch input</th></tr></table></body></html>"
        with self.assertRaisesRegex(ParseError, "no se encontró la tabla"):
            parse_official_pricing(page)

    def test_row_with_wrong_price_count_is_rejected(self):
        rows = list(TEN_MODELS)
        rows[0] = ("Opus 4", [15, 75, 18.75, 30])  # faltan precios
        with self.assertRaisesRegex(ParseError, "claude-opus-4: 4 precios"):
            parse_official_pricing(_table(rows))

    def test_too_few_models_is_rejected(self):
        with self.assertRaisesRegex(ParseError, "solo 9 modelos"):
            parse_official_pricing(_table(TEN_MODELS[:9]))

    def test_duplicate_model_is_rejected(self):
        with self.assertRaisesRegex(ParseError, "modelo repetido"):
            parse_official_pricing(_table(TEN_MODELS + [("Haiku 4.5", [1, 5, 1.25, 2, 0.1])]))

    def test_ten_prices_without_threshold_is_rejected(self):
        rows = list(TEN_MODELS)
        rows[0] = ("Opus 4", [15, 75, 18.75, 30, 1.5, 15, 75, 18.75, 30, 1.5])
        with self.assertRaisesRegex(ParseError, "sin umbral"):
            parse_official_pricing(_table(rows))

    def test_fetch_page_is_a_callable_with_default_url(self):
        self.assertTrue(pricing_official.OFFICIAL_URL.startswith("https://"))
        self.assertTrue(callable(pricing_official.fetch_page))


if __name__ == "__main__":
    unittest.main()
