#!/usr/bin/env python3
"""query_analytics.sh: суммы за всё окно и строки по дням, подставной ответ API.

До 22.12.2026 скрипт брал из ответа первое значение каждого показателя, то есть
один день из четырнадцати, и отдавал его как цифру за период.
"""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPTS_DIR = Path(__file__).resolve().parents[1]


def stat(day, field, value):
    return {"date": day, "field": field, "value": value}


def item(text, statistics, kind="QUERY", other="/"):
    return {
        "text_indicator": {"type": kind, "value": text},
        "popular_complementary_indicator": {"type": "URL", "value": other},
        "statistics": statistics,
    }


TWO_DAYS = [
    stat("2026-12-05", "IMPRESSIONS", 10.0), stat("2026-12-05", "CLICKS", 1.0),
    stat("2026-12-05", "POSITION", 4.0), stat("2026-12-05", "CTR", 10.0), stat("2026-12-05", "DEMAND", 100.0),
    stat("2026-12-06", "IMPRESSIONS", 30.0), stat("2026-12-06", "CLICKS", 5.0),
    stat("2026-12-06", "POSITION", 8.0), stat("2026-12-06", "CTR", 16.6), stat("2026-12-06", "DEMAND", 140.0),
]


class QueryAnalyticsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        for name in ("common.sh", "query_analytics.sh"):
            shutil.copyfile(SCRIPTS_DIR / name, self.scripts / name)
        with (self.scripts / "common.sh").open("a", encoding="utf-8") as script:
            script.write('''
webmaster_raw_get() { echo "network is not allowed in tests" >&2; return 1; }
webmaster_raw_post() {
    printf '%s\\n' "$2" >> "$TEST_API_LOG"
    cat "$TEST_API_RESPONSE"
}
''')
        cache = self.root / "cache"
        cache.mkdir()
        (cache / "user_id.txt").write_text("123", encoding="utf-8")
        self.queries = cache / "host_https_example.com_443" / "queries"
        self.response = self.root / "response.json"
        self.api_log = self.root / "api.log"
        self.environment = {
            "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "TMPDIR": str(self.root / "tmp"),
            "YANDEX_WEBMASTER_TOKEN": "test-token",
            "TEST_API_RESPONSE": str(self.response), "TEST_API_LOG": str(self.api_log),
        }

    def answer(self, items, text=None, count=None):
        if text is None:
            text = json.dumps({"count": len(items) if count is None else count, "text_indicator_to_statistics": items},
                              ensure_ascii=False, separators=(",", ":"))
        self.response.write_text(text, encoding="utf-8")

    def run_script(self, *args):
        return subprocess.run(
            ["/bin/sh", str(self.scripts / "query_analytics.sh"), "--host-id", "https:example.com:443", *args],
            env=self.environment, capture_output=True, text=True, timeout=20,
        )

    def rows(self, prefix):
        files = sorted(self.queries.glob(prefix + "_*.tsv"))
        self.assertEqual(len(files), 1, files)
        lines = files[0].read_text(encoding="utf-8").splitlines()
        header = lines[0].split("\t")
        return [dict(zip(header, line.split("\t"))) for line in lines[1:]]

    def test_totals_cover_every_day_not_the_first_one(self):
        self.answer([item("имплантация зубов", TWO_DAYS)])
        result = self.run_script("--text-indicator", "QUERY")
        self.assertEqual(result.returncode, 0, result.stderr)
        row, = self.rows("analytics")
        self.assertEqual(row, {"text": "имплантация зубов", "impressions": "40", "clicks": "6", "ctr": "15.00",
                               "position": "7.00", "demand": "240"})
        self.assertIn("Period: 2026-12-05..2026-12-06, days: 2", result.stdout)

    def test_daily_rows_are_saved_for_measurements(self):
        self.answer([item("/implantaciya/", TWO_DAYS, "URL", "имплантация"),
                     item("/ceny/", [stat("2026-12-06", "IMPRESSIONS", 0.0), stat("2026-12-06", "CLICKS", 0.0)], "URL")])
        result = self.run_script("--text-indicator", "URL")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = self.rows("daily")
        self.assertEqual([(r["date"], r["text"], r["impressions"], r["clicks"], r["position"]) for r in rows],
                         [("2026-12-05", "/implantaciya/", "10", "1", "4.00"),
                          ("2026-12-06", "/implantaciya/", "30", "5", "8.00"),
                          ("2026-12-06", "/ceny/", "0", "0", "")])
        name = next(self.queries.glob("daily_*.tsv")).name
        self.assertIn(name, result.stdout)
        self.assertIn(next(self.queries.glob("analytics_*.tsv")).name, result.stdout)

    def test_days_of_neighbour_texts_do_not_mix(self):
        self.answer([item("а", [stat("2026-12-05", "IMPRESSIONS", 3.0), stat("2026-12-05", "POSITION", 2.0)]),
                     item("б", [stat("2026-12-05", "CLICKS", 1.0), stat("2026-12-06", "IMPRESSIONS", 4.0)])])
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual([(r["text"], r["impressions"], r["clicks"], r["position"]) for r in self.rows("analytics")],
                         [("а", "3", "0", "2.00"), ("б", "4", "1", "-")])

    def test_key_order_spaces_and_quotes(self):
        text = ('{ "text_indicator_to_statistics" : [ { "popular_complementary_indicator" : { "value" : "/a", "type" : "URL" }, '
                '"text_indicator" : { "value" : "клиника \\"зуб {24}\\" отзывы", "type" : "QUERY" }, "statistics" : [ '
                '{ "field" : "IMPRESSIONS", "value" : 1.2E1, "date" : "2026-12-05" }, '
                '{ "value" : 2, "field" : "CLICKS", "date" : "2026-12-05T00:00:00.000+03:00" } ] } ], "count" : 1 }')
        self.answer([], text)
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        row, = self.rows("analytics")
        self.assertEqual((row["text"], row["impressions"], row["clicks"]), ('клиника "зуб {24}" отзывы', "12", "2"))

    def test_brace_at_the_end_of_text_does_not_break_the_row(self):
        self.answer([item("зуб {", TWO_DAYS), item("{", TWO_DAYS), item("цена", TWO_DAYS)])
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual([(r["text"], r["impressions"]) for r in self.rows("analytics")],
                         [("зуб {", "40"), ("{", "40"), ("цена", "40")])

    def test_missing_rows_are_reported(self):
        self.answer([item("а", TWO_DAYS)], count=700)
        self.assertIn("repeat with --offset 1.", self.run_script().stdout)
        self.answer([item("а", TWO_DAYS)], count=1)
        self.assertNotIn("Warning", self.run_script("--limit", "10").stdout)

    def test_answer_without_dates_is_an_error_not_a_number(self):
        self.answer([item("имплантация", [{"field": "IMPRESSIONS", "value": 5.0}])])
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("format has changed", result.stderr)
        self.assertEqual(list(self.queries.glob("*.tsv")), [])

    def test_empty_answer_is_empty_table(self):
        self.answer([])
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.rows("analytics"), [])
        self.assertIn("Total results: 0", result.stdout)

    def test_cache_key_covers_filters(self):
        self.answer([item("а", TWO_DAYS)])
        for args in ((), (), ("--region-ids", "213"), ("--limit", "50"), ("--filter-impressions", ">10")):
            self.assertEqual(self.run_script(*args).returncode, 0)
        self.assertEqual(len(self.api_log.read_text(encoding="utf-8").splitlines()), 4)
        self.assertEqual(len(list(self.queries.glob("analytics_*.tsv"))), 4)


if __name__ == "__main__":
    unittest.main()
