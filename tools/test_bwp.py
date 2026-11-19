"""Unit tests for BISE Bahawalpur (BWP) Detail Crawler, HTML parser, and MS Access storage."""
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crawl_bwp_detail import BWPDetailCrawler
from bise.boards.crawlers import CRAWLERS, DETAIL, BWPCrawler
from bise.boards.registry import BOARDS
from bise.models import StudentResult, SubjectMark
from bise.storage.access_store import AccessStore

SAMPLE_BWP_PASS_HTML = """
<html>
<body>
<table>
  <tr><td>Roll No :</td><td>500001</td><td>Reg No:</td><td>1240082658  App Type: 1</td></tr>
  <tr><td>Student Name:</td><td>IQRA BIBI</td><td>Father Name:</td><td>MUHAMMAD BILAL</td></tr>
  <tr><td>Institute:</td><td>CRESCENT PUBLIC SCHOOL HIGH FOR GIRLS BAHAWALNAGAR</td></tr>
</table>

<table>
  <tr><th>Part First</th><th>Part Second</th><th>PercentileScore</th><th>Grade</th><th>Total</th></tr>
  <tr><th>Subjects</th><th>Theory</th><th>Subjects</th><th>Theory</th><th>Practical</th></tr>
  <tr><td>TRQI</td><td>38</td><td>TRQII</td><td>34</td><td></td><td>72.00</td><td>C+</td><td>72</td></tr>
  <tr><td>URDI</td><td>48</td><td>URDII</td><td>52</td><td></td><td>67.57</td><td>C</td><td>100</td></tr>
  <tr><td>ENGI</td><td>60</td><td>ENGII</td><td>48</td><td></td><td>72.00</td><td>C+</td><td>108</td></tr>
  <tr><td>ISL</td><td>82</td><td></td><td></td><td></td><td>82.00</td><td>B+</td><td>82</td></tr>
  <tr><td></td><td></td><td>PS</td><td>38</td><td></td><td>38.00</td><td>E</td><td>38</td></tr>
  <tr><td>MATHI</td><td>48</td><td>MATHII</td><td>38</td><td></td><td>57.33</td><td>D+</td><td>86</td></tr>
  <tr><td>PHYI</td><td>36</td><td>PHYII</td><td>38</td><td>30</td><td>69.33</td><td>C</td><td>104</td></tr>
  <tr><td>CHEI</td><td>48</td><td>CHEII</td><td>27</td><td>21</td><td>64.00</td><td>C</td><td>96</td></tr>
  <tr><td>CSEI</td><td>48</td><td>CSEII</td><td>46</td><td>42</td><td>90.67</td><td>A+</td><td>136</td></tr>
</table>

<table>
  <tr><td>Result:</td><td>822</td></tr>
  <tr><td>Status:</td><td>Pass</td></tr>
</table>
</body>
</html>
"""

SAMPLE_BWP_REAPPEAR_HTML = """
<html>
<body>
<table>
  <tr><td>Roll No :</td><td>500002</td><td>Reg No:</td><td>1240004266  App Type: 2</td></tr>
  <tr><td>Student Name:</td><td>FATIMA SHABBIR</td><td>Father Name:</td><td>SHABBIR AHMAD</td></tr>
  <tr><td>Institute:</td><td>PUNJAB PUBLIC GIRLS HIGH SCHOOL BAHAWALNAGAR</td></tr>
</table>

<table>
  <tr><th>Part First</th><th>Part Second</th><th>PercentileScore</th><th>Grade</th><th>Total</th></tr>
  <tr><th>Subjects</th><th>Theory</th><th>Subjects</th><th>Theory</th><th>Practical</th></tr>
  <tr><td>TRQI</td><td>38</td><td>TRQII</td><td>24</td><td></td><td>62.00</td><td>C</td><td>62</td></tr>
  <tr><td>URDI</td><td>44</td><td>URDII</td><td>43</td><td></td><td>58.78</td><td>D+</td><td>87</td></tr>
  <tr><td>ENGI</td><td>52</td><td>ENGII</td><td>25</td><td></td><td>51.33</td><td>D+</td><td>77</td></tr>
  <tr><td>ISL</td><td>73</td><td></td><td></td><td></td><td>73.00</td><td>C+</td><td>73</td></tr>
  <tr><td></td><td></td><td>PS</td><td>29</td><td></td><td></td><td></td><td></td></tr>
  <tr><td>MATHI</td><td>25</td><td>MATHII</td><td>18</td><td></td><td></td><td></td><td></td></tr>
  <tr><td>PHYI</td><td>23</td><td>PHYII</td><td>13</td><td>30</td><td></td><td></td><td></td></tr>
  <tr><td>CHEI</td><td>20</td><td>CHEII</td><td>13</td><td>23</td><td></td><td></td><td></td></tr>
  <tr><td>BIOI</td><td>22</td><td>BIOII</td><td>27</td><td>26</td><td>50.00</td><td>D+</td><td>75</td></tr>
</table>

<table>
  <tr><td>Result:</td><td>PS,MATHII,PHYII(TH),CHEII(TH)</td></tr>
  <tr><td>Status:</td><td>Re-Appear</td></tr>
</table>
</body>
</html>
"""


class TestBWPDetailCrawler(unittest.TestCase):
    def setUp(self):
        self.crawler = BWPDetailCrawler(db_filename="test_bwp_temp.accdb")

    def tearDown(self):
        self.crawler.store.close()
        db_path = self.crawler.store.path
        if db_path.exists():
            db_path.unlink()

    def test_parse_pass_student(self):
        res = self.crawler.parse_result("500001", SAMPLE_BWP_PASS_HTML)
        self.assertIsNotNone(res)
        self.assertEqual(res.board, "BWP")
        self.assertEqual(res.roll_no, "500001")
        self.assertEqual(res.name, "IQRA BIBI")
        self.assertEqual(res.father_name, "MUHAMMAD BILAL")
        self.assertEqual(res.obtained_marks, 822)
        self.assertEqual(res.total_marks, 1200)
        self.assertEqual(res.grade, "B")
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.group, "Science")
        self.assertEqual(len(res.subjects), 9)

        # Verify specific subject marks
        trq = next(s for s in res.subjects if s.subject == "TRQ")
        self.assertEqual(trq.obtained, 72)
        self.assertEqual(trq.grade, "C+")

        cse = next(s for s in res.subjects if s.subject == "CSE")
        self.assertEqual(cse.obtained, 136)
        self.assertEqual(cse.grade, "A+")

    def test_parse_reappear_student(self):
        res = self.crawler.parse_result("500002", SAMPLE_BWP_REAPPEAR_HTML)
        self.assertIsNotNone(res)
        self.assertEqual(res.board, "BWP")
        self.assertEqual(res.roll_no, "500002")
        self.assertEqual(res.name, "FATIMA SHABBIR")
        self.assertIsNone(res.obtained_marks)
        self.assertEqual(res.status, "RE-APPEAR")
        self.assertEqual(res.group, "Science")
        self.assertEqual(len(res.subjects), 9)

        # Check failed subject (PS)
        ps = next(s for s in res.subjects if s.subject == "PS")
        self.assertEqual(ps.obtained, 29)
        self.assertIsNone(ps.grade)

        # Check passed subject (TRQ)
        trq = next(s for s in res.subjects if s.subject == "TRQ")
        self.assertEqual(trq.obtained, 62)
        self.assertEqual(trq.grade, "C")

    def test_access_db_storage(self):
        res = self.crawler.parse_result("500001", SAMPLE_BWP_PASS_HTML)
        self.crawler.store.save([res])

        cur = self.crawler.store.conn.cursor()
        cur.execute("SELECT roll_no, name, obtained_marks, grade, status FROM results WHERE roll_no='500001'")
        row = cur.fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row[0], "500001")
        self.assertEqual(row[1], "IQRA BIBI")
        self.assertEqual(row[2], 822)
        self.assertEqual(row[3], "B")
        self.assertEqual(row[4], "PASS")

        cur.execute("SELECT COUNT(*) FROM subject_marks WHERE roll_no='500001'")
        count = cur.fetchone()[0]
        self.assertEqual(count, 9)

    def test_bwp_registration(self):
        self.assertIn("BWP", BOARDS)
        self.assertEqual(BOARDS["BWP"].method, "lookup")
        self.assertIn("BWP", CRAWLERS)
        self.assertEqual(CRAWLERS["BWP"], BWPCrawler)
        self.assertIn("BWP", DETAIL)
        self.assertEqual(DETAIL["BWP"], BWPCrawler)


if __name__ == "__main__":
    unittest.main()
