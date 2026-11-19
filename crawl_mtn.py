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

    def __init__(self, db_filename: str = "punjab_federal_matric_results.accdb", pdf_path: Path | None = None):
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
    p = argparse.ArgumentParser(description="BISE Multan 2026 Matric Gazette Ingestion")
    p.add_argument("--limit", type=int, help="Maximum number of students to parse and ingest")
    p.add_argument(
        "--pages",
        type=lambda s: tuple(map(int, s.split("-"))),
        help="Zero-indexed page range (e.g. 0-5)",
    )
    p.add_argument(
        "--db",
        type=str,
        default="punjab_federal_matric_results.accdb",
        help="Target MS Access database filename in data/output/access/",
    )
    args = p.parse_args()

    crawler = MultanCrawler(db_filename=args.db)
    crawler.run(limit=args.limit, pages=args.pages)


if __name__ == "__main__":
    main()
