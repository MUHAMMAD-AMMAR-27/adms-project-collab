"""Unit tests for BISE Sargodha (SGD) Gazette Parser."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bise.boards.gazettes import PARSERS, _sgd_grade, parse_sgd
from bise.boards.registry import BOARDS
from bise.storage.router import make_store


class TestSargodha(unittest.TestCase):
    PDF_PATH = ROOT / "data" / "raw" / "SGD" / "Sargodha_SSC_Annual_2026_Gazette.pdf"

    def test_sgd_registry(self):
        self.assertIn("SGD", BOARDS)
        b = BOARDS["SGD"]
        self.assertEqual(b.name, "BISE Sargodha")
        self.assertEqual(b.region, "Punjab")
        self.assertEqual(b.method, "gazette")
        self.assertIn("gazette", b.urls)

    def test_sgd_parser_registered(self):
        self.assertIn("SGD", PARSERS)
        self.assertEqual(PARSERS["SGD"], parse_sgd)

    def test_grade(self):
        self.assertEqual(_sgd_grade(1050, 1200), "A+")
        self.assertEqual(_sgd_grade(960, 1200), "A+")
        self.assertEqual(_sgd_grade(959, 1200), "A")
        self.assertEqual(_sgd_grade(840, 1200), "A")
        self.assertEqual(_sgd_grade(720, 1200), "B")
        self.assertEqual(_sgd_grade(600, 1200), "C")
        self.assertEqual(_sgd_grade(480, 1200), "D")
        self.assertEqual(_sgd_grade(396, 1200), "E")
        self.assertEqual(_sgd_grade(350, 1200), "F")

    def test_router_sgd_target(self):
        store = make_store("Punjab", "SGD")
        self.assertEqual(store.path.name, "sargodha.csv")
        self.assertEqual(store.path.parent.name, "csv")
        store.close()

    @unittest.skipUnless(
        (ROOT / "data" / "raw" / "SGD" / "Sargodha_SSC_Annual_2026_Gazette.pdf").exists(),
        "Sargodha gazette PDF not downloaded",
    )
    def test_parse_sgd_result_page(self):
        from bise.boards import gazettes

        gazettes.PAGE_RANGE = (198, 200)
        results = list(parse_sgd(self.PDF_PATH))
        self.assertGreaterEqual(len(results), 300)
        by_roll = {r.roll_no: r for r in results}

        # Pass with marks
        r = by_roll["500001"]
        self.assertEqual(r.name, "HANIA AROOJ")
        self.assertEqual(r.obtained_marks, 833)
        self.assertEqual(r.grade, "B")
        self.assertEqual(r.status, "PASS")

        # Compartment / failure status, no marks
        r2 = by_roll["500002"]
        self.assertEqual(r2.name, "SABA")
        self.assertIsNone(r2.obtained_marks)
        self.assertIn("TILL 2ND", r2.status)


if __name__ == "__main__":
    unittest.main()
