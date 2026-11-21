#!/usr/bin/env python3
"""Tests for the consent-gated SGD subject enricher (no real student data)."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tools.enrich_sgd_subjects as tool
from bise.models import StudentResult

CARD_HTML = """
<div>
  <span>Name</span><span>TEST STUDENT</span>
  <span>Father Name</span><span>TEST FATHER</span>
  <table>
    <tr><th>Subject</th><th>Max Marks</th><th>Marks Obtained</th><th>Grade</th></tr>
    <tr><td>ENGLISH</td><td>100</td><td>78</td><td>B</td></tr>
    <tr><td>URDU</td><td>100</td><td>82</td><td>A</td></tr>
    <tr><td>PHYSICS</td><td>75</td><td>60</td><td>25</td><td>20</td><td>100</td><td>80</td><td>B</td></tr>
    <tr><td>TOTAL</td><td>1200</td><td>833</td><td>B</td></tr>
  </table>
</div>
"""


class FakeResponse:
    status_code = 200

    def __init__(self, text: str):
        self.text = text


class ParserTests(unittest.TestCase):
    def test_subjects_are_parsed_and_total_row_ignored(self):
        marks = tool.parse_subjects(CARD_HTML)
        by_name = {m.subject: m for m in marks}
        self.assertEqual(set(by_name), {"ENGLISH", "URDU", "PHYSICS"})
        self.assertEqual((by_name["ENGLISH"].total, by_name["ENGLISH"].obtained), (100, 78))
        self.assertEqual(by_name["PHYSICS"].total, 100)
        self.assertEqual(by_name["PHYSICS"].obtained, 80)
        self.assertEqual(by_name["PHYSICS"].grade, "B")

    def test_identity_fields(self):
        name, father, marks = tool.parse_card(CARD_HTML)
        self.assertEqual(name, "TEST STUDENT")
        self.assertEqual(father, "TEST FATHER")
        self.assertTrue(marks)

    def test_no_record_page(self):
        self.assertTrue(tool.is_no_record("No Record Found! Please check your Roll Number."))
        self.assertFalse(tool.is_no_record(CARD_HTML))


class EnrichTests(unittest.TestCase):
    def test_consent_file_and_csv_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "sargodha.csv"
            with csv_path.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=StudentResult.COLUMNS)
                w.writeheader()
                w.writerow({
                    "board": "SGD", "year": 2026, "exam": "SSC Annual",
                    "roll_no": "621166", "name": "OLD NAME", "father_name": "",
                    "group": "", "institution": "TEST SCHOOL", "total_marks": 1200,
                    "obtained_marks": 833, "grade": "B", "status": "PASS",
                })

            consent = root / "consent.csv"
            consent.write_text("roll_no,bform\n621166,ABCDEFGHIJKLM\n", encoding="utf-8")

            pairs = tool.read_consent(consent, 10)
            self.assertEqual(pairs, [("621166", "ABCDEFGHIJKLM")])

            with patch.object(tool.requests.Session, "post",
                              return_value=FakeResponse(CARD_HTML)):
                stats = tool.enrich(csv_path, pairs, year=2026, session=1,
                                    delay=0, raw_dir=None, refresh=False)

            self.assertEqual(stats, {"attempted": 1, "found": 1, "no_record": 0,
                                     "error": 0, "skipped": 0})

            with csv_path.open(newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row["name"], "TEST STUDENT")
            self.assertEqual(row["ENGLISH Obtained"], "78")
            self.assertEqual(row["PHYSICS Obtained"], "80")
            self.assertEqual(row["institution"], "TEST SCHOOL")
            self.assertEqual(row["obtained_marks"], "833")

    def test_existing_subjects_not_requeried_without_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "sargodha.csv"
            header = list(StudentResult.COLUMNS) + ["ENGLISH Total", "ENGLISH Obtained", "ENGLISH Grade"]
            with csv_path.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=header)
                w.writeheader()
                w.writerow({c: "" for c in header} | {
                    "board": "SGD", "year": 2026, "exam": "SSC Annual",
                    "roll_no": "621166", "ENGLISH Obtained": "70",
                })

            with patch.object(tool.requests.Session, "post") as post:
                stats = tool.enrich(csv_path, [("621166", "ABCDEFGHIJKLM")],
                                    year=2026, session=1, delay=0,
                                    raw_dir=None, refresh=False)
            post.assert_not_called()
            self.assertEqual(stats["skipped"], 1)


if __name__ == "__main__":
    unittest.main()
