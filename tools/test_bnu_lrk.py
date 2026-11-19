"""Unit test for BISE Bannu (BNU) and BISE Larkana (LRK) lookup crawlers."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import unittest
from bise.boards.crawlers import BNUCrawler, LRKCrawler
from bise.models import StudentResult, SubjectMark
from bise.storage.router import make_store


SAMPLE_BNU_HTML = """
<html>
<body>
<table id="tblStudent">
  <tr><td>Roll No</td><td>123456</td></tr>
  <tr><td>Name</td><td>MUHAMMAD TARIQ</td></tr>
  <tr><td>Father Name</td><td>ABDUL GHAFOOR</td></tr>
  <tr><td>School</td><td>GOVT HIGH SCHOOL NO 1 BANNU</td></tr>
  <tr><td>Group</td><td>SCIENCE</td></tr>
  <tr><td>Total Marks</td><td>1200</td></tr>
  <tr><td>Obtained Marks</td><td>985</td></tr>
  <tr><td>Grade</td><td>A+</td></tr>
  <tr><td>Remarks</td><td>PASS</td></tr>
</table>

<table id="tblDMC">
  <tr><th>Subject</th><th>Theory</th><th>Practical</th><th>Total</th><th>Grade</th></tr>
  <tr><td>ENGLISH</td><td>60</td><td>-</td><td>75</td><td>A</td></tr>
  <tr><td>URDU</td><td>65</td><td>-</td><td>75</td><td>A+</td></tr>
  <tr><td>ISLAMIYAT (COMPULSORY)</td><td>45</td><td>-</td><td>50</td><td>A+</td></tr>
  <tr><td>PAKISTAN STUDIES</td><td>42</td><td>-</td><td>50</td><td>A</td></tr>
  <tr><td>MATHEMATICS</td><td>70</td><td>-</td><td>75</td><td>A+</td></tr>
  <tr><td>PHYSICS</td><td>55</td><td>15</td><td>75</td><td>A+</td></tr>
  <tr><td>CHEMISTRY</td><td>52</td><td>14</td><td>75</td><td>A+</td></tr>
  <tr><td>BIOLOGY</td><td>54</td><td>14</td><td>75</td><td>A+</td></tr>
</table>
</body>
</html>
"""

SAMPLE_LRK_JSON = """
[{"ID":0,"RollNo":"214001","Name":"FAIZ MUHAMMAD","FName":"GHULAM NABI","Caste":"TAGAR","Year":"2025-2026","Result":"Pass","Marks":"674","Grade":"B","Remarks":"","District":"Larkana","Institute":"1. GOVT: PILOT HIGHER SECONDARY SCHOOL LARKANA","Class":"SSC-II","CGroup":"Science"}]
"""

SAMPLE_LRK_HTML = """
<html>
<body>
<table id="candidate_info">
  <tr><td>Candidate Name</td><td>AYAZ ALI</td></tr>
  <tr><td>Father's Name</td><td>GHULAM SARWAR</td></tr>
  <tr><td>Seat No.</td><td>105210</td></tr>
  <tr><td>School</td><td>GOVT PILOT HIGHER SECONDARY SCHOOL LARKANA</td></tr>
  <tr><td>Group</td><td>SCIENCE</td></tr>
  <tr><td>Total Marks Obtained</td><td>742</td></tr>
  <tr><td>Maximum Marks</td><td>850</td></tr>
  <tr><td>Grade</td><td>A-1</td></tr>
  <tr><td>Result</td><td>PASS</td></tr>
</table>

<table id="subject_breakdown">
  <tr><th>Subject</th><th>Max Marks</th><th>Obtained Marks</th><th>Grade</th></tr>
  <tr><td>SINDHI (SALEES)</td><td>100</td><td>85</td><td>A-1</td></tr>
  <tr><td>ENGLISH</td><td>100</td><td>82</td><td>A-1</td></tr>
  <tr><td>PAKISTAN STUDIES</td><td>75</td><td>65</td><td>A-1</td></tr>
  <tr><td>ISLAMIAT NORMAL</td><td>75</td><td>68</td><td>A-1</td></tr>
  <tr><td>MATHEMATICS</td><td>100</td><td>90</td><td>A-1</td></tr>
  <tr><td>PHYSICS</td><td>100</td><td>88</td><td>A-1</td></tr>
  <tr><td>CHEMISTRY</td><td>100</td><td>84</td><td>A-1</td></tr>
  <tr><td>BIOLOGY</td><td>100</td><td>80</td><td>A-1</td></tr>
</table>
</body>
</html>
"""


class TestBNUAndLRKCrawlers(unittest.TestCase):
    def test_bnu_crawler_parse(self):
        c = BNUCrawler()
        res = c.parse("123456", SAMPLE_BNU_HTML)
        self.assertIsNotNone(res)
        self.assertEqual(res.board, "BNU")
        self.assertEqual(res.roll_no, "123456")
        self.assertEqual(res.name, "MUHAMMAD TARIQ")
        self.assertEqual(res.father_name, "ABDUL GHAFOOR")
        self.assertEqual(res.obtained_marks, 985)
        self.assertEqual(res.total_marks, 1200)
        self.assertEqual(res.grade, "A+")
        self.assertEqual(res.status, "PASS")
        self.assertEqual(len(res.subjects), 8)

        # Verify physics theory+practical sum
        phy = next(s for s in res.subjects if s.subject == "PHYSICS")
        self.assertEqual(phy.obtained, 70)  # 55 + 15
        self.assertEqual(phy.total, 75)

    def test_lrk_crawler_parse(self):
        c = LRKCrawler()
        res = c.parse("105210", SAMPLE_LRK_HTML)
        self.assertIsNotNone(res)
        self.assertEqual(res.board, "LRK")
        self.assertEqual(res.roll_no, "105210")
        self.assertEqual(res.name, "AYAZ ALI")
        self.assertEqual(res.father_name, "GHULAM SARWAR")
        self.assertEqual(res.obtained_marks, 742)
        self.assertEqual(res.total_marks, 850)
        self.assertEqual(res.grade, "A-1")
        self.assertEqual(res.status, "PASS")
        self.assertEqual(len(res.subjects), 8)

        mth = next(s for s in res.subjects if s.subject == "MATHEMATICS")
        self.assertEqual(mth.obtained, 90)
        self.assertEqual(mth.total, 100)

    def test_lrk_crawler_parse_json(self):
        c = LRKCrawler()
        res = c.parse("214001", SAMPLE_LRK_JSON)
        self.assertIsNotNone(res)
        self.assertEqual(res.board, "LRK")
        self.assertEqual(res.roll_no, "214001")
        self.assertEqual(res.name, "FAIZ MUHAMMAD")
        self.assertEqual(res.father_name, "GHULAM NABI")
        self.assertEqual(res.obtained_marks, 674)
        self.assertEqual(res.total_marks, 1100)
        self.assertEqual(res.grade, "B")
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.group, "Science")
        self.assertIn("PILOT HIGHER SECONDARY SCHOOL", res.institution)

    def test_bnu_storage_routing(self):
        store = make_store("KPK")
        self.assertEqual(store.__class__.__name__, "TxtStore")
        path = store._path("BNU")
        self.assertEqual(path.name, "BNU_matric_results.txt")

    def test_lrk_storage_routing(self):
        from bise.storage.router import REGION_STORAGE
        self.assertEqual(REGION_STORAGE["Sindh"], "mysql")

    def test_bnu_gazette_parser_sample(self):
        from bise.boards import gazettes
        pdf = ROOT / "data" / "raw" / "BNU" / "Bannu_SSC_Annual_2026_Gazette.pdf"
        if pdf.exists():
            gazettes.PAGE_RANGE = (48, 50)
            results = list(gazettes.parse_bnu(pdf))
            gazettes.PAGE_RANGE = None
            self.assertGreater(len(results), 0)
            self.assertEqual(results[0].board, "BNU")
            self.assertTrue(results[0].roll_no.isdigit())

    def test_lrk_gazette_parser_sample(self):
        from bise.boards import gazettes
        pdf = ROOT / "data" / "raw" / "LRK" / "Larkana_SSC_Annual_2026_Gazette.pdf"
        if pdf.exists():
            gazettes.PAGE_RANGE = (10, 11)
            results = list(gazettes.parse_lrk(pdf))
            gazettes.PAGE_RANGE = None
            self.assertGreater(len(results), 0)
            self.assertEqual(results[0].board, "LRK")
            self.assertTrue(results[0].roll_no.isdigit())


if __name__ == "__main__":
    unittest.main()
