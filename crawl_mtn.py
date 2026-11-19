#!/usr/bin/env python3
"""BISE Multan (MTN) Matriculation Gazette Crawler & Ingestion Tool.

Parses the official BISE Multan SSC 1st Annual 2026 Examination Result Gazette PDF
(1,119 pages, covering roll numbers 100001 to 600172).

Features:
- Extracts Roll Number, Candidate Name, Marks Obtained, Letter Grade, and Exam Status.
- Handles multi-line failure subject lists and compartment remarks.
- Saves records directly to MS Access (.accdb) database per Punjab regional specification.
- Tracks metrics and generates summary reports in data/output/mtn_summary.json and .txt.

Usage:
    python crawl_mtn.py --limit 50
    python crawl_mtn.py --pages 0-5
    python crawl_mtn.py --db multan_matric_results.accdb
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Iterator

from bise.http import PoliteSession
from bise.models import StudentResult
from bise.storage.access_store import AccessStore

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data" / "output"
ACCESS_DIR = DATA_DIR / "access"
RAW_DIR = BASE_DIR / "data" / "raw" / "MTN"

GAZETTE_URL = "https://drive.google.com/uc?export=download&id=1uUTvRkv53w4-Rbq2T0_PGQvgYJHsCoD9"
GAZETTE_FILENAME = "Multan_SSC_Annual_2026_Gazette.pdf"

YEAR = 2026
EXAM = "SSC Annual"
TOTAL_MARKS = 1200

MTN_START = re.compile(r"^(\d{6})\s*(.*)$")
MTN_SUBJ_PAT = r"(?<!\w)(UR-[AB]|ENG-[AB]|ISL|HQURAN-[AB]|PS|MATHS-[AB]|G\.MATHS-[AB]|PHY-[AB]|PHY-PR|CH-[AB]|CH-PR|BIO-[AB]|BIO-PR|CSC-[AB]|CSC-PR|CIV-[AB]|ECO-[AB]|EDU-[AB]|ARB-[AB]|PER-[AB]|PST)(?!\w)"
MTN_SUBJ_SPLIT = re.compile(
    r"([A-Za-z])("
    r"UR-[AB]|ENG-[AB]|ISL|HQURAN-[AB]|PS|MATHS-[AB]|PHY-[AB]|PHY-PR|CH-[AB]|CH-PR|BIO-[AB]|BIO-PR|CSC-[AB]|CIV-[AB]"
    r")"
)


def calc_grade(marks: int | None, total: int = TOTAL_MARKS) -> str:
    if not marks or not total:
        return ""
    pct = (marks / total) * 100
    if pct >= 80:
        return "A+"
    if pct >= 70:
        return "A"
    if pct >= 60:
        return "B"
    if pct >= 50:
        return "C"
    if pct >= 40:
        return "D"
    if pct >= 33:
        return "E"
    return "F"


class MultanCrawler:
    BOARD = "MTN"

    def __init__(self, db_filename: str = "multan_matric_results.accdb", pdf_path: Path | None = None):
        ACCESS_DIR.mkdir(parents=True, exist_ok=True)
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        self.db_filename = db_filename
        self.store = AccessStore(ACCESS_DIR, filename=db_filename)
        self.pdf_path = pdf_path or (RAW_DIR / GAZETTE_FILENAME)
        self.summary_json = DATA_DIR / "mtn_summary.json"
        self.summary_txt = DATA_DIR / "mtn_summary.txt"

    def ensure_pdf(self) -> Path:
        if self.pdf_path.exists() and self.pdf_path.stat().st_size > 0:
            return self.pdf_path

        # Check any pdf in RAW_DIR
        local_pdfs = sorted(RAW_DIR.glob("*.pdf")) + sorted(RAW_DIR.glob("*.PDF"))
        if local_pdfs:
            self.pdf_path = local_pdfs[0]
            return self.pdf_path

        print(f"[MTN] Downloading 2026 Matric Gazette from Google Drive...")
        http = PoliteSession(delay=1.0)
        self.pdf_path = http.download(GAZETTE_URL, RAW_DIR / GAZETTE_FILENAME)
        print(f"[MTN] Downloaded gazette ({self.pdf_path.stat().st_size:,} bytes)")
        return self.pdf_path

    def parse_pages(self, pages: tuple[int, int] | None = None) -> Iterator[StudentResult]:
        import pdfplumber

        pdf_file = self.ensure_pdf()
        print(f"[MTN] Reading {pdf_file.name} ...")
        with pdfplumber.open(pdf_file) as pdf:
            selected_pages = (
                pdf.pages if pages is None else pdf.pages[pages[0]:pages[1] + 1]
            )
            for p in selected_pages:
                text_preview = p.extract_text() or ""
                if "Multan" not in text_preview and "Result Gazette" not in text_preview and not any(
                    re.search(r"\b1\d{5}\b", ln) for ln in text_preview.splitlines()[:5]
                ):
                    p.flush_cache()
                    continue

                w, h = p.width, p.height
                cols = [
                    (0, 65, 318, h),
                    (318, 65, w, h),
                ]
                for box in cols:
                    crop = p.crop(box)
                    col_txt = crop.extract_text(x_tolerance=1.5) or ""
                    merged = []
                    for line in col_txt.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        m = MTN_START.match(line)
                        if m:
                            merged.append(line)
                        elif merged:
                            merged[-1] += " " + line

                    for item in merged:
                        m = MTN_START.match(item)
                        if not m:
                            continue
                        roll = m.group(1)
                        rest = m.group(2).strip()

                        m_pass = re.search(r"^(.*?)\s+(\d{3,4})$", rest)
                        if m_pass:
                            name = m_pass.group(1).strip()
                            marks = int(m_pass.group(2))
                            yield StudentResult(
                                self.BOARD,
                                YEAR,
                                EXAM,
                                roll,
                                name=name,
                                total_marks=TOTAL_MARKS,
                                obtained_marks=marks,
                                grade=calc_grade(marks),
                                status="PASS",
                            )
                            continue

                        m_abs = re.search(r"^(.*?)\s+ABSENT$", rest)
                        if m_abs:
                            name = m_abs.group(1).strip()
                            yield StudentResult(
                                self.BOARD,
                                YEAR,
                                EXAM,
                                roll,
                                name=name,
                                total_marks=TOTAL_MARKS,
                                status="ABSENT",
                            )
                            continue

                        rest_split = MTN_SUBJ_SPLIT.sub(r"\1 \2", rest)
                        m_fail = re.search(r"^(.*?)\s+(" + MTN_SUBJ_PAT + r".*)$", rest_split)
                        if m_fail:
                            name = m_fail.group(1).strip()
                            status = m_fail.group(2).strip()
                            yield StudentResult(
                                self.BOARD,
                                YEAR,
                                EXAM,
                                roll,
                                name=name,
                                total_marks=TOTAL_MARKS,
                                status=status,
                            )
                            continue

                        m_other = re.search(
                            r"^(.*?)\s+(RCD\b.*|RWH\b.*|CANCELLED\b.*|DISQUALIFIED\b.*|FAIL\b.*)$",
                            rest_split,
                        )
                        if m_other:
                            name = m_other.group(1).strip()
                            status = m_other.group(2).strip()
                            yield StudentResult(
                                self.BOARD,
                                YEAR,
                                EXAM,
                                roll,
                                name=name,
                                total_marks=TOTAL_MARKS,
                                status=status,
                            )
                            continue

                        yield StudentResult(
                            self.BOARD,
                            YEAR,
                            EXAM,
                            roll,
                            name=rest,
                            total_marks=TOTAL_MARKS,
                            status="UNKNOWN",
                        )
                p.flush_cache()

    def probe_online_portal(self, roll_no: str = "100006") -> dict:
        """Audit BISE Multan online search endpoint and demonstrate reCAPTCHA enforcement."""
        import requests
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        print(f"\n[MTN-AUDIT] Probing BISE Multan online search endpoint for Roll No {roll_no}...")
        portal_url = "https://results.bisemultan.edu.pk/archive"
        fetch_url = "https://results.bisemultan.edu.pk/archive/fetch"

        session = requests.Session()
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Referer": portal_url,
        })

        audit_data = {
            "timestamp": datetime.now().isoformat(),
            "target_portal": portal_url,
            "target_fetch_endpoint": fetch_url,
            "roll_no_tested": roll_no,
            "session_code": "cyNmMzE5dzRzZ2FubnVhbDIwMjY~",
            "exam_title": "SSC (10th/Combined) 1st Annual 2026",
            "csrf_extracted": False,
            "server_http_status": None,
            "recaptcha_enforced": False,
            "server_response": None,
            "audit_verdict": None,
        }

        try:
            r = session.get(portal_url, timeout=10, verify=False)
            m = re.search(r"value:\s*[\x27\x22]([a-f0-9]{32})[\x27\x22]", r.text)
            if not m:
                audit_data["audit_verdict"] = "CSRF token extraction failed"
                return audit_data

            csrf_token = m.group(1)
            audit_data["csrf_extracted"] = True
            audit_data["csrf_token"] = csrf_token

            payload = {
                "level": "tenth",
                "rno": roll_no,
                "session": "cyNmMzE5dzRzZ2FubnVhbDIwMjY~",
                "csrf_res_name": csrf_token,
                "g-recaptcha-response": "",
            }

            print(f"[MTN-AUDIT] Sending programmatic query to {fetch_url} (without Google token)...")
            res = session.post(fetch_url, data=payload, timeout=10, verify=False)
            audit_data["server_http_status"] = res.status_code

            try:
                data = res.json()
                audit_data["server_response"] = data
                if "reCAPTCHA" in data.get("message", ""):
                    audit_data["recaptcha_enforced"] = True
                    audit_data["audit_verdict"] = (
                        "CONFIRMED: Server strictly enforces Google reCAPTCHA v2 token verification on backend. "
                        "Programmatic bot queries are blocked."
                    )
            except Exception:
                audit_data["server_response"] = res.text[:200]
                audit_data["audit_verdict"] = f"Unexpected response (HTTP {res.status_code})"

        except Exception as e:
            audit_data["audit_verdict"] = f"Connection error: {e}"

        print("=" * 68)
        print(" BISE MULTAN ONLINE ENDPOINT AUDIT & RECAPTCHA PROBE REPORT")
        print("=" * 68)
        print(f" Target Endpoint   : {audit_data['target_fetch_endpoint']}")
        print(f" Tested Roll No    : {audit_data['roll_no_tested']}")
        print(f" Session ID Tested : {audit_data['session_code']} ({audit_data['exam_title']})")
        print(f" CSRF Token Active : {audit_data['csrf_extracted']}")
        print(f" HTTP Status Code  : {audit_data['server_http_status']}")
        print(f" Server Message    : {json.dumps(audit_data['server_response'])}")
        print(f" reCAPTCHA Gate    : {'ACTIVE / ENFORCED' if audit_data['recaptcha_enforced'] else 'INACTIVE'}")
        print(f" Technical Verdict : {audit_data['audit_verdict']}")
        print("=" * 68)

        audit_path = DATA_DIR / "mtn_online_audit.json"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        audit_path.write_text(json.dumps(audit_data, indent=2))
        print(f"[MTN-AUDIT] Probe log and evidence saved -> {audit_path}\n")
        return audit_data

    def run(self, limit: int | None = None, pages: tuple[int, int] | None = None, batch_size: int = 500) -> int:
        results = self.parse_pages(pages)
        if limit:
            results = itertools.islice(results, limit)

        start_time = time.time()
        total_saved = 0
        status_counts = {"PASS": 0, "ABSENT": 0, "FAIL/COMPARTMENT": 0, "OTHER": 0}
        grade_counts = {}

        try:
            while batch := list(itertools.islice(results, batch_size)):
                self.store.save(batch)
                total_saved += len(batch)
                for r in batch:
                    if r.status == "PASS":
                        status_counts["PASS"] += 1
                        grade_counts[r.grade] = grade_counts.get(r.grade, 0) + 1
                    elif r.status == "ABSENT":
                        status_counts["ABSENT"] += 1
                    elif "TILL" in r.status or any(s in r.status for s in ["-A", "-B", "-PR", "FAIL"]):
                        status_counts["FAIL/COMPARTMENT"] += 1
                    else:
                        status_counts["OTHER"] += 1

                elapsed = time.time() - start_time
                rate = total_saved / elapsed if elapsed > 0 else 0
                print(
                    f"[MTN] saved {total_saved} results -> {self.db_filename} "
                    f"({rate:.1f} rec/s)",
                    flush=True,
                )
        finally:
            self.store.close()

        elapsed = time.time() - start_time
        self._write_summary(total_saved, elapsed, status_counts, grade_counts)
        print(f"[MTN] finished: {total_saved} results processed in {elapsed:.1f}s.")
        return total_saved

    def _write_summary(self, total: int, elapsed: float, status_counts: dict, grade_counts: dict):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        summary = {
            "board": "MTN",
            "exam": "SSC Annual 2026",
            "timestamp": datetime.now().isoformat(),
            "total_processed": total,
            "elapsed_seconds": round(elapsed, 2),
            "processing_speed_rps": round(total / elapsed, 1) if elapsed > 0 else 0,
            "storage_path": str(ACCESS_DIR / self.db_filename),
            "status_distribution": status_counts,
            "grade_distribution": grade_counts,
        }
        self.summary_json.write_text(json.dumps(summary, indent=2))

        lines = [
            "=" * 60,
            "BISE MULTAN (MTN) 2026 MATRIC CRAWLER SUMMARY REPORT",
            "=" * 60,
            f"Run Timestamp       : {summary['timestamp']}",
            f"Total Processed     : {total:,} records",
            f"Elapsed Time        : {summary['elapsed_seconds']} s",
            f"Processing Speed    : {summary['processing_speed_rps']} records/sec",
            f"MS Access Target    : {summary['storage_path']}",
            "-" * 60,
            "EXAM STATUS BREAKDOWN:",
        ]
        for st, c in status_counts.items():
            pct = (c / total * 100) if total else 0
            lines.append(f"  - {st:<18}: {c:>6} ({pct:>5.1f}%)")
        lines.append("-" * 60)
        lines.append("GRADE BREAKDOWN (Passing Students):")
        for gr in sorted(grade_counts.keys()):
            c = grade_counts[gr]
            pct = (c / status_counts["PASS"] * 100) if status_counts["PASS"] else 0
            lines.append(f"  - Grade {gr:<10}: {c:>6} ({pct:>5.1f}%)")
        lines.append("=" * 60)
        self.summary_txt.write_text("\n".join(lines))


def main():
    p = argparse.ArgumentParser(description="BISE Multan 2026 Matric Gazette Ingestion & Portal Audit")
    p.add_argument("--limit", type=int, help="Maximum number of students to parse and ingest")
    p.add_argument(
        "--pages",
        type=lambda s: tuple(map(int, s.split("-"))),
        help="Zero-indexed page range (e.g. 0-5)",
    )
    p.add_argument(
        "--db",
        type=str,
        default="multan_matric_results.accdb",
        help="Target MS Access database filename in data/output/access/",
    )
    p.add_argument(
        "--probe",
        action="store_true",
        help="Probe and audit BISE Multan online portal to demonstrate reCAPTCHA enforcement to instructors/collaborators",
    )
    p.add_argument(
        "--roll",
        type=str,
        default="100006",
        help="Roll number to test when running --probe (default: 100006)",
    )
    args = p.parse_args()

    crawler = MultanCrawler(db_filename=args.db)

    if args.probe:
        crawler.probe_online_portal(roll_no=args.roll)
        if not args.limit and not args.pages:
            return

    crawler.run(limit=args.limit, pages=args.pages)


if __name__ == "__main__":
    main()
