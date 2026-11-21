"""Unit tests for BISE Multan (MTN) Gazette Parser and Ingestion System."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bise.boards.gazettes import PARSERS, _mtn_grade, parse_mtn
from bise.boards.registry import BOARDS
from bise.models import StudentResult
from bise.storage.access_store import AccessStore, _connect


class TestMultan(unittest.TestCase):
    PDF_PATH = ROOT / "data" / "raw" / "MTN" / "Multan_SSC_Annual_2026_Gazette.pdf"

    def test_mtn_registry(self):
        """Verify MTN registration in central registry."""
        self.assertIn("MTN", BOARDS)
        b = BOARDS["MTN"]
        self.assertEqual(b.name, "BISE Multan")
        self.assertEqual(b.region, "Punjab")
        self.assertEqual(b.method, "gazette")
        self.assertIn("gazette", b.urls)

    def test_mtn_parser_registered(self):
        """Verify parse_mtn is in gazettes.PARSERS."""
        self.assertIn("MTN", PARSERS)
        self.assertEqual(PARSERS["MTN"], parse_mtn)

    def test_calc_grade(self):
        """Verify standard Punjab 1200 marks scale grading."""
        self.assertEqual(_mtn_grade(1050, 1200), "A+")  # 87.5%
        self.assertEqual(_mtn_grade(960, 1200), "A+")   # 80.0%
        self.assertEqual(_mtn_grade(959, 1200), "A")    # 79.9%
        self.assertEqual(_mtn_grade(840, 1200), "A")    # 70.0%
        self.assertEqual(_mtn_grade(720, 1200), "B")    # 60.0%
        self.assertEqual(_mtn_grade(600, 1200), "C")    # 50.0%
        self.assertEqual(_mtn_grade(480, 1200), "D")    # 40.0%
        self.assertEqual(_mtn_grade(396, 1200), "E")    # 33.0%
        self.assertEqual(_mtn_grade(350, 1200), "F")    # 29.1%
        self.assertEqual(_mtn_grade(None, 1200), "")

    @unittest.skipUnless(
        (ROOT / "data" / "raw" / "MTN" / "Multan_SSC_Annual_2026_Gazette.pdf").exists(),
        "Multan gazette PDF not downloaded",
    )
    def test_parse_mtn_page1(self):
        """Verify extraction from actual Page 1 of Multan Gazette."""
        from bise.boards import gazettes

        gazettes.PAGE_RANGE = (0, 0)
        results = list(parse_mtn(self.PDF_PATH))
        self.assertGreaterEqual(len(results), 100)

        by_roll = {r.roll_no: r for r in results}
        self.assertIn("100001", by_roll)
        self.assertIn("100006", by_roll)
        self.assertIn("100017", by_roll)

        # 100001: Maria Hassan (fail / compartment)
        r1 = by_roll["100001"]
        self.assertEqual(r1.name, "MARIA HASSAN")
        self.assertIsNone(r1.obtained_marks)
        self.assertIn("PHY-A", r1.status)
        self.assertIn("CH-A", r1.status)

        # 100006: Muhammad Sulaiman (pass, 843 marks)
        r6 = by_roll["100006"]
        self.assertEqual(r6.name, "MUHAMMAD SULAIMAN")
        self.assertEqual(r6.obtained_marks, 843)
        self.assertEqual(r6.grade, "A")
        self.assertEqual(r6.status, "PASS")

        # 100017: Amna Akbar (pass, 1011 marks, A+)
        r17 = by_roll["100017"]
        self.assertEqual(r17.name, "AMNA Akbar".upper())
        self.assertEqual(r17.obtained_marks, 1011)
        self.assertEqual(r17.grade, "A+")
        self.assertEqual(r17.status, "PASS")

    @unittest.skipUnless(
        (ROOT / "data" / "raw" / "MTN" / "Multan_SSC_Annual_2026_Gazette.pdf").exists(),
        "Multan gazette PDF not downloaded",
    )
    def test_glued_name_subject_handling(self):
        """Verify candidate 100040 where name was glued to subject."""
        from bise.boards import gazettes

        gazettes.PAGE_RANGE = (0, 0)
        results = list(parse_mtn(self.PDF_PATH))
        by_roll = {r.roll_no: r for r in results}
        self.assertIn("100040", by_roll)
        r40 = by_roll["100040"]
        self.assertEqual(r40.name, "HAFIZA NABEELA KANWAL")
        self.assertIn("ENG-B", r40.status)

    def test_router_mtn_target(self):
        """Verify regional router routes MTN to data/output/csv/multan.csv."""
        from bise.storage.router import make_store
        store = make_store("Punjab", "MTN")
        self.assertEqual(store.path.name, "multan.csv")
        self.assertEqual(store.path.parent.name, "csv")
        store.close()

    def test_access_storage_mtn(self):
        """Verify saving and querying MTN records in MS Access."""
        test_dir = ROOT / "data" / "output" / "access"
        test_db = "test_mtn_unit.accdb"
        target_path = test_dir / test_db
        if target_path.exists():
            target_path.unlink()

        store = AccessStore(test_dir, filename=test_db)
        samples = [
            StudentResult(
                board="MTN",
                year=2026,
                exam="SSC Annual",
                roll_no="100006",
                name="MUHAMMAD SULAIMAN",
                total_marks=1200,
                obtained_marks=843,
                grade="A",
                status="PASS",
            ),
            StudentResult(
                board="MTN",
                year=2026,
                exam="SSC Annual",
                roll_no="100001",
                name="MARIA HASSAN",
                total_marks=1200,
                obtained_marks=None,
                grade="",
                status="PHY-A CH-A CH-B TILL SA-2028",
            ),
        ]
        store.save(samples)
        store.close()

        conn = _connect(target_path)
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM results WHERE board='MTN'")
        cnt = cur.fetchone()[0]
        self.assertEqual(cnt, 2)

        cur.execute("SELECT name, obtained_marks, grade, status FROM results WHERE board='MTN' AND roll_no='100006'")
        row = cur.fetchone()
        self.assertEqual(row[0], "MUHAMMAD SULAIMAN")
        self.assertEqual(row[1], 843)
        self.assertEqual(row[2], "A")
        self.assertEqual(row[3], "PASS")
        conn.close()

        # Clean up unit test database
        if target_path.exists():
            target_path.unlink()


if __name__ == "__main__":
    unittest.main()
