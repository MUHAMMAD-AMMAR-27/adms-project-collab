#!/usr/bin/env python3
"""BISE Bahawalpur (BWP) Matriculation Detail Crawler & Subject-Marks Scraper.

Fetches complete student result cards including individual subject marks from:
    https://results.bisebwp.pk/indexSSC_PII.aspx

Features:
- Solves distorted 5-digit image CAPTCHA locally via dual-engine neural OCR (bise.ocr).
- Enforces MSCaptcha minimum render timeout (5.2s) to prevent bot rejection.
- Extracts Student Name, Father Name, Registration No, School/Institute, Status, Group, Total/Obtained Marks, and Subject Breakdown.
- Directly stores records into MS Access (.accdb) database (data/output/access/bahawalpur_matric_results.accdb).
- Tracks progress and metrics in data/output/bwp_summary.json and bwp_summary.txt.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from bise.models import StudentResult, SubjectMark
from bise.ocr import solve_text_captcha
from bise.storage.access_store import AccessStore

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data" / "output"
ACCESS_DIR = DATA_DIR / "access"


def _int(val: str | None) -> int | None:
    if not val:
        return None
    val = re.sub(r"[^\d]", "", str(val))
    return int(val) if val else None


def _calc_punjab_grade(obt: int | None, tot: int | None) -> str:
    if obt is None or not tot:
        return ""
    pct = (obt / tot) * 100
    if pct >= 80:
        return "A+"
    elif pct >= 70:
        return "A"
    elif pct >= 60:
        return "B"
    elif pct >= 50:
        return "C"
    elif pct >= 40:
        return "D"
    elif pct >= 33:
        return "E"
    return "F"


class BWPDetailCrawler:
    BOARD = "BWP"
    EXAM_NAME = "SSC Annual"
    BASE_URL = "https://results.bisebwp.pk/indexSSC_PII.aspx"
    MIN_CAPTCHA_WAIT = 5.2  # MSCaptcha enforces a minimum 5-second human delay

    def __init__(
        self,
        db_filename: str = "bahawalpur_matric_results.accdb",
        delay: float = 5.2,
        auto_ocr: bool = True,
        interactive: bool = False,
        year: int = 2026,
        exam_type: str = "1",
    ):
        self.year = year
        self.exam_type = exam_type
        self.delay = max(delay, self.MIN_CAPTCHA_WAIT)
        self.auto_ocr = auto_ocr
        self.interactive = interactive
        self.db_filename = db_filename

        ACCESS_DIR.mkdir(parents=True, exist_ok=True)
        self.store = AccessStore(ACCESS_DIR, filename=db_filename)

        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Referer": self.BASE_URL,
            "Origin": "https://results.bisebwp.pk",
        })

        self.summary_json = DATA_DIR / "bwp_summary.json"
        self.summary_txt = DATA_DIR / "bwp_summary.txt"
        self._init_summary()

    def _init_summary(self):
        if self.summary_json.exists():
            try:
                self._stats = json.loads(self.summary_json.read_text())
                return
            except Exception:
                pass
        self._stats = {
            "board": "BWP",
            "year": self.year,
            "database": str(self.store.path),
            "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "total_attempted": 0,
            "total_added": 0,
            "total_subjects_added": 0,
            "records": [],
        }
        self._save_summary()

    def _save_summary(self):
        self._stats["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.summary_json.write_text(json.dumps(self._stats, indent=2))

        lines = [
            "=" * 70,
            "BISE BAHAWALPUR MATRIC RESULTS - DATA SUMMARY REPORT",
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
        for r in self._stats.get("records", [])[-50:]:
            lines.append(
                f"{r.get('roll_no', ''):<10} {r.get('name', '')[:22]:<24} "
                f"{str(r.get('obtained_marks', '')):10} {r.get('grade', ''):<8} "
                f"{r.get('status', '')[:10]:<12} {r.get('subjects_count', 0)}"
            )
        lines.append("=" * 70)
        self.summary_txt.write_text("\n".join(lines))

    def fetch_form(self) -> dict | None:
        """Fetch fresh ASP.NET form state and CAPTCHA image."""
        try:
            resp = self.session.get(self.BASE_URL, timeout=30)
            soup = BeautifulSoup(resp.text, "lxml")

            data = {inp["name"]: inp.get("value", "") for inp in soup.find_all("input") if inp.get("name")}
            img = soup.find("img", src=lambda x: x and "captchaimage" in str(x).lower())

            img_bytes = b""
            if img and img.get("src"):
                c_url = urljoin(self.BASE_URL, img["src"])
                c_resp = self.session.get(c_url, timeout=15)
                img_bytes = c_resp.content

            return {
                "data": data,
                "captcha_bytes": img_bytes,
                "fetched_at": time.time(),
            }
        except Exception as e:
            print(f"[BWP HTTP] Error connecting to server: {e}", file=sys.stderr)
            return None

    def fetch_result(self, roll_no: str, max_retries: int = 4) -> str | None:
        """Submit query for one roll number with CAPTCHA solving and delay pacing."""
        for attempt in range(max_retries):
            form = self.fetch_form()
            if not form or not form.get("captcha_bytes"):
                time.sleep(2)
                continue

            code = ""
            if self.auto_ocr and form["captcha_bytes"]:
                code = solve_text_captcha(form["captcha_bytes"])
                if len(code) < 4:
                    continue

            if not code and self.interactive:
                tmp_path = Path("/tmp/bise_bwp_captcha.png")
                tmp_path.write_bytes(form["captcha_bytes"])
                print(f"\n[BWP] CAPTCHA image saved to: {tmp_path}")
                try:
                    code = input(f"[BWP] Enter CAPTCHA for roll {roll_no} (or 'skip'): ").strip()
                except EOFError:
                    return None
                if code.lower() == "skip":
                    return None

            if not code:
                print(f"[BWP] No CAPTCHA provided for roll {roll_no}")
                return None

            # Enforce minimum human delay required by MSCaptcha
            elapsed = time.time() - form["fetched_at"]
            if elapsed < self.delay:
                time.sleep(self.delay - elapsed)

            payload = dict(form["data"])
            payload["ctl00$ContentPlaceHolder1$txtHSSCPIRollNo"] = str(roll_no)
            payload["ctl00$ContentPlaceHolder1$txtCaptcha"] = code
            payload["ctl00$ContentPlaceHolder1$btnHSSCAPI"] = "View Result"
            payload.pop("ctl00$ContentPlaceHolder1$btnHSSCSearchByName", None)
            payload.pop("ctl00$ContentPlaceHolder1$ctl00", None)  # exclude refresh button

            try:
                post_resp = self.session.post(self.BASE_URL, data=payload, timeout=(10, 45))
                html = post_resp.text
            except (requests.Timeout, requests.ConnectionError, requests.RequestException) as e:
                print(f"[BWP HTTP] Roll {roll_no}: Network error ({type(e).__name__}), retrying in 3s (attempt {attempt+1}/{max_retries})...")
                time.sleep(3)
                continue

            if "Invalid Captcha" in html or "invalid captcha" in html.lower():
                print(f"[BWP] Roll {roll_no}: Invalid CAPTCHA (attempt {attempt+1}/{max_retries}), retrying...")
                time.sleep(1)
                continue

            return html

        return None

    def parse_result(self, roll_no: str, html: str) -> StudentResult | None:
        """Extract student record and detailed subject marks from BWP result HTML."""
        if not html:
            return None
        if "No Record Found" in html or "Record Not Found" in html or "Invalid Roll" in html:
            return None

        soup = BeautifulSoup(html, "lxml")

        # Check for error element
        err = soup.find(id="ContentPlaceHolder1_lbErrorMessage")
        if err and err.text.strip():
            msg = err.text.strip().lower()
            if "invalid" in msg or "not found" in msg or "no record" in msg:
                return None

        # Extract labeled fields from all table cells
        info: dict[str, str] = {}
        for td in soup.find_all(["td", "th"]):
            t = td.get_text(strip=True)
            if ":" in t and len(t) < 35:
                nxt = td.find_next_sibling(["td", "th"])
                if nxt:
                    key = t.replace(":", "").strip().lower()
                    info[key] = nxt.get_text(strip=True)

        name = info.get("student name", "")
        fname = info.get("father name", "")
        inst = info.get("institute", "")
        res_val = info.get("result", "")
        stat_val = info.get("status", "")

        tot_marks = 1200
        obt_marks = None
        if res_val.isdigit():
            obt_marks = int(res_val)

        status = stat_val.upper() if stat_val else ("PASS" if obt_marks else "UNKNOWN")

        group = "General"
        grade = _calc_punjab_grade(obt_marks, tot_marks) if status == "PASS" else ""

        # Subject table has "percentile" and no child tables
        subj_table = None
        for tbl in soup.find_all("table"):
            txt = tbl.get_text().lower()
            if "percentile" in txt and len(tbl.find_all("table")) == 0:
                subj_table = tbl
                break

        subjects: list[SubjectMark] = []
        if subj_table:
            rows = subj_table.find_all("tr")
            for r in rows[2:]:  # skip header rows
                cols = [td.get_text(strip=True) for td in r.find_all(["td", "th"])]
                if len(cols) < 5:
                    continue
                s1_name = cols[0]
                s1_th = cols[1]
                s2_name = cols[2] if len(cols) > 2 else ""
                s2_th = cols[3] if len(cols) > 3 else ""
                pr = cols[4] if len(cols) > 4 else ""
                s_grade = cols[6] if len(cols) > 6 else ""
                s_tot = cols[7] if len(cols) > 7 else ""

                if s1_name and s2_name:
                    base_name = re.sub(r"I+$", "", s1_name)
                    subj_title = base_name if base_name else f"{s1_name}/{s2_name}"
                elif s1_name:
                    subj_title = s1_name
                elif s2_name:
                    subj_title = s2_name
                else:
                    continue

                if any(k in subj_title.upper() for k in ["BIO", "PHY", "CHE", "CSE"]):
                    group = "Science"

                s_obt = None
                if s_tot.isdigit():
                    s_obt = int(s_tot)
                else:
                    parts = [int(p) for p in [s1_th, s2_th, pr] if p.isdigit()]
                    if parts:
                        s_obt = sum(parts)

                subjects.append(SubjectMark(
                    subject=subj_title,
                    total=None,
                    obtained=s_obt,
                    grade=s_grade or None,
                ))

        if not name and not subjects:
            return None

        return StudentResult(
            board=self.BOARD,
            year=self.year,
            exam=self.EXAM_NAME,
            roll_no=str(roll_no),
            name=name,
            father_name=fname,
            group=group,
            institution=inst,
            total_marks=tot_marks,
            obtained_marks=obt_marks,
            grade=grade,
            status=status,
            subjects=subjects,
        )

    def crawl_range(self, start: int, end: int, limit: int | None = None):
        """Crawl a range of roll numbers and track progress."""
        print(f"\n{'='*70}")
        print(f"BISE BAHAWALPUR DETAIL CRAWLER STARTED")
        print(f"Range: {start} to {end} | Year: {self.year} | Storage: {self.db_filename}")
        if limit:
            print(f"Limit: {limit} students")
        print(f"OCR Mode: {'ENABLED' if self.auto_ocr else 'OFF (Interactive/Prompt)'}")
        print(f"{'='*70}\n")

        added_this_run = 0
        for roll in range(start, end + 1):
            if limit and added_this_run >= limit:
                print(f"[BWP LIMIT] Reached limit of {limit} students. Stopping.")
                break

            s_roll = str(roll)

            # Skip if already in database (resume capability)
            cur = self.store.conn.cursor()
            cur.execute("SELECT 1 FROM results WHERE board=? AND [year]=? AND roll_no=?",
                        (self.BOARD, self.year, s_roll))
            if cur.fetchone():
                print(f"[BWP SKIP] Roll {s_roll} already exists in {self.db_filename}")
                continue

            self._stats["total_attempted"] += 1

            html = self.fetch_result(s_roll)
            if not html:
                print(f"[BWP] Roll {s_roll}: No response or skipped.")
                self._save_summary()
                continue

            record = self.parse_result(s_roll, html)
            if not record:
                print(f"[BWP] Roll {s_roll}: No student record found.")
                self._save_summary()
                continue

            # Save to dedicated MS Access database
            self.store.save([record])
            added_this_run += 1

            subj_count = len(record.subjects)
            self._stats["total_added"] += 1
            self._stats["total_subjects_added"] += subj_count
            self._stats["records"].append({
                "roll_no": record.roll_no,
                "name": record.name,
                "father_name": record.father_name,
                "obtained_marks": record.obtained_marks,
                "total_marks": record.total_marks,
                "grade": record.grade,
                "status": record.status,
                "subjects_count": subj_count,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
            self._save_summary()

            print(
                f"[BWP ADDED] Roll {record.roll_no}: {record.name} | "
                f"Marks: {record.obtained_marks}/{record.total_marks} | "
                f"Grade: {record.grade or '-'} | Status: {record.status} | "
                f"Subjects: {subj_count} | Total in DB: {self._stats['total_added']}"
            )

        self.store.close()
        print(f"\n[BWP DONE] Finished range {start}-{end}.")
        print(f"Total students added   : {self._stats['total_added']}")
        print(f"Total subjects recorded: {self._stats['total_subjects_added']}")
        print(f"Database location      : {self.store.path}")
        print(f"Summary JSON report    : {self.summary_json}")
        print(f"Human-readable report  : {self.summary_txt}\n")


def main():
    parser = argparse.ArgumentParser(description="BISE Bahawalpur Result Card & Subject Marks Crawler")
    parser.add_argument("--roll", type=int, help="Single roll number to fetch")
    parser.add_argument("--from", dest="from_roll", type=int, help="Start roll number")
    parser.add_argument("--to", dest="to_roll", type=int, help="End roll number")
    parser.add_argument("--limit", type=int, help="Max number of students to crawl")
    parser.add_argument("--interactive", action="store_true", help="Prompt manually for CAPTCHA instead of automated OCR")
    parser.add_argument("--db", default="bahawalpur_matric_results.accdb", help="MS Access database filename")
    parser.add_argument("--delay", type=float, default=5.2, help="Polite delay between requests (min 5.2s for MSCaptcha)")
    parser.add_argument("--year", type=int, default=2026, help="Examination year (default: 2026)")
    parser.add_argument("--type", default="1", help="Exam type: 1 (SSC First Annual)")

    args = parser.parse_args()

    if args.roll:
        start = end = args.roll
    elif args.from_roll:
        start = args.from_roll
        end = args.to_roll if args.to_roll else (start + (args.limit or 50) - 1)
    elif args.limit:
        start = 500001
        end = start + (args.limit * 5)
    else:
        start = 500001
        end = 500010

    crawler = BWPDetailCrawler(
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
