"""BISE Lahore Detail Result Card & Subject-Marks Crawler.

Fetches student result cards (including subject-wise marks) from
https://result.biselahore.com/ and saves them into a dedicated MS Access
database file (data/output/access/lahore_matric_results.accdb).

Also maintains real-time summary files:
  - data/output/lhr_summary.json (live stats & record audit)
  - data/output/lhr_summary.txt  (human-readable report)

Usage examples:
  # Interactive mode (prompts you for CAPTCHA):
  .venv/bin/python crawl_lhr_detail.py --roll 500123

  # Range query:
  .venv/bin/python crawl_lhr_detail.py --from 500100 --to 500110

  # Automated OCR mode (uses local pytesseract):
  .venv/bin/python crawl_lhr_detail.py --from 500100 --to 500105 --auto-ocr

  # Custom database output:
  .venv/bin/python crawl_lhr_detail.py --roll 500123 --db my_custom_lhr.accdb
"""
import argparse
import io
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Iterator

try:
    sys.stdout.reconfigure(line_buffering=True)
except Exception:
    pass

from bs4 import BeautifulSoup
import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from bise.http import PoliteSession
from bise.models import StudentResult, SubjectMark
from bise.ocr import solve_text_captcha
from bise.storage.access_store import AccessStore

STATE_DIR = ROOT / "data" / "state"
OUT_DIR = ROOT / "data" / "output"
ACCESS_DIR = OUT_DIR / "access"


def _int(val) -> int | None:
    if val is None:
        return None
    val = re.sub(r"[^\d]", "", str(val).strip())
    return int(val) if val else None


class LHRDetailCrawler:
    """Crawler for BISE Lahore's ASP.NET result portal with subject marks extraction."""

    BASE_URL = "https://result.biselahore.com/"
    BOARD = "LHR"
    EXAM_NAME = "SSC Annual"

    def __init__(
        self,
        db_filename: str = "lahore_matric_results.accdb",
        delay: float = 2.0,
        auto_ocr: bool = True,
        interactive: bool = False,
        year: int = 2026,
        exam_type: str = "2",
    ):
        self.db_filename = db_filename
        self.delay = delay
        self.auto_ocr = auto_ocr
        self.interactive = interactive
        self.year = year
        self.exam_type = exam_type

        ACCESS_DIR.mkdir(parents=True, exist_ok=True)
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        OUT_DIR.mkdir(parents=True, exist_ok=True)

        self.store = AccessStore(ACCESS_DIR, filename=self.db_filename)
        self.session = PoliteSession(delay=self.delay)
        self.state_file = STATE_DIR / "LHR_detail_state.json"
        self.summary_json = OUT_DIR / "lhr_summary.json"
        self.summary_txt = OUT_DIR / "lhr_summary.txt"

        self._stats = {
            "board": "LHR",
            "database": str(ACCESS_DIR / self.db_filename),
            "year": self.year,
            "total_attempted": 0,
            "total_added": 0,
            "total_subjects_added": 0,
            "records": [],
            "last_updated": None,
        }
        self._load_summary()

    def _load_summary(self):
        if self.summary_json.exists():
            try:
                self._stats = json.loads(self.summary_json.read_text())
            except Exception:
                pass

    def _save_summary(self):
        self._stats["last_updated"] = datetime.now().isoformat()
        self.summary_json.write_text(json.dumps(self._stats, indent=2))

        # Generate human-readable text report
        lines = [
            "=" * 70,
            "BISE LAHORE MATRIC RESULTS - DATA SUMMARY REPORT",
            "=" * 70,
            f"Database file : {self._stats.get('database')}",
            f"Last updated  : {self._stats.get('last_updated')}",
            f"Total queries : {self._stats.get('total_attempted')}",
            f"Students added: {self._stats.get('total_added')}",
            f"Subjects marks: {self._stats.get('total_subjects_added')}",
            "-" * 70,
            f"{'Roll No':<10} {'Name':<24} {'Marks':<10} {'Grade':<8} {'Status':<12} {'Subjects'}",
            "-" * 70,
        ]
        for r in self._stats.get("records", [])[-50:]:  # last 50 in text summary
            lines.append(
                f"{r.get('roll_no', ''):<10} {r.get('name', '')[:22]:<24} "
                f"{str(r.get('obtained_marks', '')):10} {r.get('grade', ''):<8} "
                f"{r.get('status', '')[:10]:<12} {r.get('subjects_count', 0)}"
            )
        lines.append("=" * 70)
        self.summary_txt.write_text("\n".join(lines))

    def _solve_captcha_ocr(self, img_bytes: bytes) -> str:
        """Dual-engine CAPTCHA solver via bise.ocr (ddddocr with Tesseract 5 fallback)."""
        return solve_text_captcha(img_bytes)

    def fetch_form(self):
        """Fetch fresh ASP.NET form state and CAPTCHA."""
        try:
            resp = self.session.get(self.BASE_URL, timeout=30)
            soup = BeautifulSoup(resp.text, "lxml")

            viewstate = soup.find("input", {"name": "__VIEWSTATE"})
            viewstate_val = viewstate["value"] if viewstate else ""

            viewstate_gen = soup.find("input", {"name": "__VIEWSTATEGENERATOR"})
            viewstate_gen_val = viewstate_gen["value"] if viewstate_gen else ""

            event_val = soup.find("input", {"name": "__EVENTVALIDATION"})
            event_val_val = event_val["value"] if event_val else ""

            # Find captcha image
            captcha_img = soup.find("img", id=lambda x: x and "captcha" in x.lower())
            if not captcha_img:
                for img in soup.find_all("img"):
                    if "captcha" in img.get("src", "").lower():
                        captcha_img = img
                        break

            img_bytes = b""
            if captcha_img and captcha_img.get("src"):
                c_src = captcha_img["src"]
                c_url = f"{self.BASE_URL.rstrip('/')}/{c_src.lstrip('/')}"
                c_resp = self.session.get(c_url, timeout=15)
                img_bytes = c_resp.content

            return {
                "viewstate": viewstate_val,
                "viewstate_gen": viewstate_gen_val,
                "event_validation": event_val_val,
                "captcha_bytes": img_bytes,
            }
        except Exception as e:
            print(f"[LHR HTTP] Error connecting to server: {e}", file=sys.stderr)
            return None

    def fetch_result(self, roll_no: str, max_retries: int = 4) -> str | None:
        """Submit query for one roll number, handling CAPTCHA."""
        for attempt in range(max_retries):
            form = self.fetch_form()
            if not form or not form.get("captcha_bytes"):
                time.sleep(2)
                continue
            code = ""

            if self.auto_ocr and form["captcha_bytes"]:
                code = self._solve_captcha_ocr(form["captcha_bytes"])
                if len(code) < 4:  # try again if OCR returned nonsense
                    continue

            if not code and self.interactive:
                # Save captcha temporarily for viewing
                tmp_path = Path("/tmp/bise_lhr_captcha.png")
                tmp_path.write_bytes(form["captcha_bytes"])
                print(f"\n[LHR] CAPTCHA image saved to: {tmp_path}")
                try:
                    code = input(f"[LHR] Enter CAPTCHA for roll {roll_no} (or 'skip'): ").strip()
                except EOFError:
                    return None
                if code.lower() == "skip":
                    return None

            if not code:
                print(f"[LHR] No CAPTCHA provided for roll {roll_no}")
                return None

            data = {
                "__VIEWSTATE": form["viewstate"],
                "__VIEWSTATEGENERATOR": form["viewstate_gen"],
                "rdlistCourse": "SSC",
                "txtFormNo": str(roll_no),
                "ddlExamType": str(self.exam_type),
                "ddlExamYear": str(self.year),
                "txtCaptcha": code,
                "Button1": "View Result",
            }
            if form["event_validation"]:
                data["__EVENTVALIDATION"] = form["event_validation"]

            try:
                post_resp = self.session.post(self.BASE_URL, data=data, timeout=(10, 45))
                html = post_resp.text
            except (requests.Timeout, requests.ConnectionError, requests.RequestException) as e:
                print(f"[LHR HTTP] Roll {roll_no}: Network error ({type(e).__name__}), retrying in 3s (attempt {attempt+1}/{max_retries})...")
                time.sleep(3)
                continue

            if "Invalid Captcha" in html or "invalid security code" in html.lower():
                print(f"[LHR] Roll {roll_no}: Invalid CAPTCHA (attempt {attempt+1}/{max_retries}), retrying...")
                time.sleep(1)
                continue

            return html

        return None

    def parse_result(self, roll_no: str, html: str) -> StudentResult | None:
        """Extract student record and detailed subject marks from result HTML."""
        if not html:
            return None
        if "No Result Found" in html or "Record Not Found" in html or "Invalid Roll" in html:
            return None

        soup = BeautifulSoup(html, "lxml")

        # Name & Father Name from direct IDs
        name_el = soup.find(id=lambda x: x and x.lower() in ("name", "lblname", "studentname"))
        fname_el = soup.find(id=lambda x: x and x.lower() in ("lblfathername", "fathername"))
        name = name_el.get_text(" ", strip=True) if name_el else ""
        fname = fname_el.get_text(" ", strip=True) if fname_el else ""

        all_text = soup.get_text(" | ", strip=True)
        if not name:
            m = re.search(r"Student\s*Name\s*[:|]\s*([^|]+)", all_text, re.I)
            if m:
                name = m.group(1).strip()
        if not fname:
            m = re.search(r"Father'?s?\s*Name\s*[:|]\s*([^|]+)", all_text, re.I)
            if m:
                fname = m.group(1).strip()

        # Group and Institution
        grp_el = soup.find(id=lambda x: x and x.lower() in ("lblgroup", "group"))
        inst_el = soup.find(id=lambda x: x and x.lower() in ("lblexamcenter", "lblschool", "lblinstitution", "school", "center"))
        grp = grp_el.get_text(" ", strip=True) if grp_el else ""
        inst = inst_el.get_text(" ", strip=True) if inst_el else ""

        if not grp:
            grp_m = re.search(r"GROUP\s*[:|]\s*([^|]+)", all_text, re.I)
            grp = grp_m.group(1).strip() if grp_m else ""
        if not inst:
            inst_m = re.search(r"Institution/District\s*[:|]\s*([^|]+)", all_text, re.I)
            inst = inst_m.group(1).strip() if inst_m else ""

        # Direct tag values for total, obtained, grade, status (if present)
        obt_el = soup.find(id=lambda x: x and x.lower() in ("lblobtainedmarks", "lblobtmarks", "lbltotal"))
        tot_el = soup.find(id=lambda x: x and x.lower() in ("lbltotalmarks", "lblmaxmarks"))
        grade_el = soup.find(id=lambda x: x and x.lower() in ("lblgrade", "grade"))
        status_el = soup.find(id=lambda x: x and x.lower() in ("lblstatus", "lblremarks", "status"))

        res_total = _int(tot_el.get_text()) if tot_el and _int(tot_el.get_text()) else 1100
        res_obt = _int(obt_el.get_text()) if obt_el and _int(obt_el.get_text()) else None
        grade = grade_el.get_text(strip=True) if grade_el and grade_el.get_text(strip=True) else ""
        status = status_el.get_text(strip=True) if status_el and status_el.get_text(strip=True) else ""

        # Subject marks grid (Table with id="GridStudentData" or mock tables)
        table = soup.find("table", id="GridStudentData")
        if not table:
            for t in soup.find_all("table"):
                tid = str(t.get("id", "")).lower()
                if "gridstudentdata" in tid or "tblsubjects" in tid or "subject" in tid:
                    table = t
                    break

        subjects: list[SubjectMark] = []

        if table:
            for tr in table.find_all("tr"):
                cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
                if not cells:
                    continue
                first = cells[0].strip()
                if first.upper() in ("SUBJECT", "TH", "SR", "S.NO", "NAME"):
                    continue
                if first.upper() == "TOTAL":
                    if len(cells) > 1 and cells[1].isdigit():
                        res_total = int(cells[1])
                    if len(cells) > 2:
                        obt_m = re.search(r"MARKS\s*OBTAINED\s*[:\s]*(\d+)(?:\s+([A-F]\+?|A1))?", cells[2], re.I)
                        if obt_m:
                            res_obt = int(obt_m.group(1))
                            grade = obt_m.group(2) or grade
                    continue

                if len(cells) >= 8:
                    s_name = cells[0].strip()
                    tot = int(cells[3]) if cells[3].isdigit() else None
                    obt = int(cells[-4]) if cells[-4].isdigit() else None
                    g = cells[-2].strip()
                    subjects.append(SubjectMark(subject=s_name, total=tot, obtained=obt, grade=g))
                elif len(cells) >= 3:
                    s_name = cells[0].strip()
                    tot = _int(cells[1]) if len(cells) > 1 else None
                    obt = _int(cells[2]) if len(cells) > 2 else None
                    g = cells[3].strip() if len(cells) > 3 else ""
                    subjects.append(SubjectMark(subject=s_name, total=tot, obtained=obt, grade=g))

        if res_obt is None:
            obt_m = re.search(r"MARKS\s*OBTAINED\s*[:\s]*(\d+)(?:\s+([A-F]\+?|A1))?", all_text, re.I)
            if obt_m:
                res_obt = int(obt_m.group(1))
                grade = obt_m.group(2) or grade

        if not status:
            if "FAIL" in all_text:
                status = "FAIL"
            elif "ABSENT" in all_text:
                status = "ABSENT"
            else:
                status = "PASS" if res_obt else "FAIL"

        if not name and not subjects:
            return None

        return StudentResult(
            board=self.BOARD,
            year=self.year,
            exam=self.EXAM_NAME,
            roll_no=str(roll_no),
            name=name,
            father_name=fname,
            group=grp,
            institution=inst,
            total_marks=res_total,
            obtained_marks=res_obt,
            grade=grade,
            status=status,
            subjects=subjects,
        )

    def crawl_range(self, start: int, end: int, limit: int | None = None):
        """Crawl a range of roll numbers and track progress in dedicated files."""
        print(f"\n{'='*70}")
        print(f"BISE LAHORE DETAIL CRAWLER STARTED")
        print(f"Range: {start} to {end} | Year: {self.year} | Storage: {self.db_filename}")
        if limit:
            print(f"Limit: {limit} students")
        print(f"OCR Mode: {'ENABLED' if self.auto_ocr else 'OFF (Interactive/Prompt)'}")
        print(f"{'='*70}\n")

        added_this_run = 0
        for roll in range(start, end + 1):
            if limit and added_this_run >= limit:
                print(f"[LHR LIMIT] Reached limit of {limit} students. Stopping.")
                break

            s_roll = str(roll)

            # Skip if already in database (resume capability)
            cur = self.store.conn.cursor()
            cur.execute("SELECT 1 FROM results WHERE board=? AND [year]=? AND roll_no=?",
                        (self.BOARD, self.year, s_roll))
            if cur.fetchone():
                print(f"[LHR SKIP] Roll {s_roll} already exists in {self.db_filename}")
                continue

            self._stats["total_attempted"] += 1

            html = self.fetch_result(s_roll)
            if not html:
                print(f"[LHR] Roll {s_roll}: No response or skipped.")
                self._save_summary()
                continue

            record = self.parse_result(s_roll, html)
            if not record:
                print(f"[LHR] Roll {s_roll}: No student record found.")
                self._save_summary()
                continue

            # Save to dedicated MS Access database
            self.store.save([record])
            added_this_run += 1

            # Update live stats
            subj_count = len(record.subjects)
            self._stats["total_added"] += 1
            self._stats["total_subjects_added"] += subj_count
            self._stats["records"].append(
                {
                    "roll_no": record.roll_no,
                    "name": record.name,
                    "father_name": record.father_name,
                    "obtained_marks": record.obtained_marks,
                    "total_marks": record.total_marks,
                    "grade": record.grade,
                    "status": record.status,
                    "subjects_count": subj_count,
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
            self._save_summary()

            print(
                f"[LHR ADDED] Roll {record.roll_no}: {record.name} | "
                f"Marks: {record.obtained_marks}/{record.total_marks} | "
                f"Grade: {record.grade or '-'} | Status: {record.status} | "
                f"Subjects: {subj_count} | Total in DB: {self._stats['total_added']}"
            )

        self.store.close()
        print(f"\n[LHR DONE] Finished range {start}-{end}.")
        print(f"Total students added   : {self._stats['total_added']}")
        print(f"Total subjects recorded: {self._stats['total_subjects_added']}")
        print(f"Database location      : {self.store.path}")
        print(f"Summary JSON report    : {self.summary_json}")
        print(f"Human-readable report  : {self.summary_txt}\n")


def main():
    parser = argparse.ArgumentParser(description="BISE Lahore Result Card & Subject Marks Crawler")
    parser.add_argument("--roll", type=int, help="Single roll number to fetch")
    parser.add_argument("--from", dest="from_roll", type=int, help="Start roll number")
    parser.add_argument("--to", dest="to_roll", type=int, help="End roll number")
    parser.add_argument("--limit", type=int, help="Max number of students to crawl")
    parser.add_argument("--interactive", action="store_true", help="Prompt manually for CAPTCHA instead of automated OCR")
    parser.add_argument("--db", default="lahore_matric_results.accdb", help="MS Access database filename")
    parser.add_argument("--delay", type=float, default=2.0, help="Polite delay between requests (seconds)")
    parser.add_argument("--year", type=int, default=2026, help="Examination year (default: 2026)")
    parser.add_argument("--type", default="2", help="Exam type: 2 (Part-II Annual), 1 (Part-I Annual)")

    args = parser.parse_args()

    if args.roll:
        start = end = args.roll
    elif args.from_roll:
        start = args.from_roll
        end = args.to_roll if args.to_roll else (start + (args.limit or 50) - 1)
    elif args.limit:
        start = 100001
        end = start + (args.limit * 5)  # allow probing room if some rolls are empty
    else:
        start = 100001
        end = 100010

    crawler = LHRDetailCrawler(
        db_filename=args.db,
        delay=args.delay,
        auto_ocr=not args.interactive,
        interactive=args.interactive,
        year=args.year,
        exam_type=args.type,
    )
    crawler.crawl_range(start, end, limit=args.limit)


if __name__ == "__main__":
    main()
