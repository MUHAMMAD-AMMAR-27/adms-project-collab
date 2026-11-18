"""Test BISE Lahore gazette entry parsing and storage integration."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import unittest
from bise.boards.gazettes import _lhr_entry
from bise.models import StudentResult
from bise.storage.router import make_store


class TestLHRParser(unittest.TestCase):
    def test_pass_entry(self):
        line = "MUHAMMAD AHMAD PASS 1054 A+"
        res = _lhr_entry("500123", line, "GOVT HIGH SCHOOL LAHORE")
        self.assertIsNotNone(res)
        self.assertEqual(res.board, "LHR")
        self.assertEqual(res.roll_no, "500123")
        self.assertEqual(res.name, "MUHAMMAD AHMAD")
        self.assertEqual(res.obtained_marks, 1054)
        self.assertEqual(res.grade, "A+")
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.institution, "GOVT HIGH SCHOOL LAHORE")
        self.assertEqual(res.total_marks, 1200)

    def test_compartment_entry(self):
        line = "ALI RAZA MTH-II PHY-II"
        res = _lhr_entry("500124", line, "DPS MODEL TOWN LAHORE")
        self.assertIsNotNone(res)
        self.assertEqual(res.board, "LHR")
        self.assertEqual(res.roll_no, "500124")
        self.assertEqual(res.name, "ALI RAZA")
        self.assertEqual(res.status, "MTH-II PHY-II")
        self.assertIsNone(res.obtained_marks)

    def test_special_status(self):
        for status in ["ABSENT", "FAIL", "CANCELLED", "WITHHELD"]:
            line = f"USMAN KHAN {status}"
            res = _lhr_entry("500125", line, "DIVISIONAL PUBLIC SCHOOL")
            self.assertIsNotNone(res)
            self.assertEqual(res.status, status)

    def test_router_mapping(self):
        store = make_store("Punjab")
        self.assertEqual(store.__class__.__name__, "AccessStore")


if __name__ == "__main__":
    unittest.main()
