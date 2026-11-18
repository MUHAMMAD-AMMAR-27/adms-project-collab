"""Unit test for crawl_lhr_detail.py parser and dedicated storage tracking."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import unittest
from crawl_lhr_detail import LHRDetailCrawler
from bise.models import StudentResult, SubjectMark


SAMPLE_RESULT_HTML = """
<html>
<body>
<div id="lblName">BILAL HUSSAIN</div>
<div id="lblFatherName">MUHAMMAD HUSSAIN</div>
<div id="lblSchool">GOVT HIGH SCHOOL LAHORE</div>
<div id="lblGroup">SCIENCE</div>
<div id="lblTotalMarks">1200</div>
<div id="lblObtainedMarks">1085</div>
<div id="lblGrade">A+</div>
<div id="lblStatus">PASS</div>

<table id="tblSubjects">
  <tr><th>Subject</th><th>Total</th><th>Obtained</th><th>Grade</th></tr>
  <tr><td>ENGLISH</td><td>75</td><td>68</td><td>A</td></tr>
  <tr><td>URDU</td><td>75</td><td>70</td><td>A+</td></tr>
  <tr><td>MATHEMATICS</td><td>75</td><td>74</td><td>A+</td></tr>
  <tr><td>PHYSICS</td><td>75</td><td>72</td><td>A+</td></tr>
  <tr><td>CHEMISTRY</td><td>75</td><td>71</td><td>A+</td></tr>
  <tr><td>BIOLOGY</td><td>75</td><td>69</td><td>A</td></tr>
  <tr><td>ISLAMIYAT</td><td>50</td><td>48</td><td>A+</td></tr>
  <tr><td>PAKISTAN STUDIES</td><td>50</td><td>47</td><td>A+</td></tr>
</table>
</body>
</html>
"""


class TestLHRDetailCrawler(unittest.TestCase):
    def setUp(self):
        self.crawler = LHRDetailCrawler(db_filename="test_lahore_temp.accdb")

    def tearDown(self):
        self.crawler.store.close()
        db_path = self.crawler.store.path
        if db_path.exists():
            db_path.unlink()

    def test_parse_result_with_subjects(self):
        res = self.crawler.parse_result("500999", SAMPLE_RESULT_HTML)
        self.assertIsNotNone(res)
        self.assertEqual(res.board, "LHR")
        self.assertEqual(res.roll_no, "500999")
        self.assertEqual(res.name, "BILAL HUSSAIN")
        self.assertEqual(res.father_name, "MUHAMMAD HUSSAIN")
        self.assertEqual(res.obtained_marks, 1085)
        self.assertEqual(res.total_marks, 1200)
        self.assertEqual(res.grade, "A+")
        self.assertEqual(res.status, "PASS")
        self.assertEqual(len(res.subjects), 8)

        # Check first and last subject
        self.assertEqual(res.subjects[0].subject, "ENGLISH")
        self.assertEqual(res.subjects[0].obtained, 68)
        self.assertEqual(res.subjects[2].subject, "MATHEMATICS")
        self.assertEqual(res.subjects[2].obtained, 74)

    def test_store_and_tracking(self):
        res = self.crawler.parse_result("500999", SAMPLE_RESULT_HTML)
        self.crawler.store.save([res])

        # Verify query from database
        cur = self.crawler.store.conn.cursor()
        cur.execute("SELECT roll_no, name, obtained_marks FROM results WHERE roll_no='500999'")
        row = cur.fetchone()
        self.assertEqual(row[0], "500999")
        self.assertEqual(row[1], "BILAL HUSSAIN")
        self.assertEqual(row[2], 1085)

        cur.execute("SELECT COUNT(*) FROM subject_marks WHERE roll_no='500999'")
        subj_count = cur.fetchone()[0]
        self.assertEqual(subj_count, 8)


if __name__ == "__main__":
    unittest.main()
