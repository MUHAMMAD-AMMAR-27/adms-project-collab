#!/usr/bin/env python3
"""Multan detail-enrichment pilot.

Takes the first N gazette rows (total marks only), fetches each real result
card through the local CAPTCHA solver, writes full subject marks into
``data/output/csv/multan.csv`` and reports validation.

Usage:
    .venv/bin/python tools/mtn_detail_pilot.py --self-test
    .venv/bin/python tools/mtn_detail_pilot.py --limit 100
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bise.boards.crawlers import MTNDetailCrawler
from bise.boards.gazettes import parse_mtn
from bise.models import StudentResult
from bise.storage.csv_store import CsvStore

RAW_PDF = ROOT / "data" / "raw" / "MTN" / "Multan_SSC_Annual_2026_Gazette.pdf"
CSV_DIR = ROOT / "data" / "output" / "csv"
CSV_NAME = "multan.csv"
STATE = ROOT / "data" / "state" / "MTN_detail_pilot.json"
REPORT = ROOT / "data" / "output" / "mtn_detail_pilot_report.json"

SAMPLE_RESPONSE = {
    "META": {"TYPE": "tenth", "VIEW_TYPE": 2, "SHOW_MAX_MARKS": True,
             "RESULT_TITLE": "SSC (10th/Combined) 1st Annual 2026"},
    "RNO": "100006", "NAME": "TEST STUDENT", "FATHER": "TEST FATHER",
    "INSTITUTE_DISTRICT": "TEST SCHOOL",
    "SUBJECTS": [
        {"TITLE": "URDU", "MAX_MARKS": 100, "PART1_TH": 45, "PART1_PR": 25,
         "PART2_TH": 40, "PART2_PR": 20, "TOTAL": 130, "GRADE": "A"},
        {"TITLE": "ENGLISH", "MAX_MARKS": 100, "PART1_TH": 40, "PART1_PR": 0,
         "PART2_TH": 35, "PART2_PR": 0, "TOTAL": 75, "GRADE": "B"},
    ],
    "THREE_PER": "", "NOTIFICATION": "Passed",
}


def self_test() -> int:
    crawler = MTNDetailCrawler()
    result = crawler.parse("100006", SAMPLE_RESPONSE)
    crawler.close()
    assert result is not None, "parse returned None"
    assert result.name == "TEST STUDENT", result.name
    assert len(result.subjects) == 2, result.subjects
    assert result.subjects[0].total == 100 and result.subjects[0].obtained == 130
    assert result.obtained_marks == 205, result.obtained_marks
    assert result.status == "PASS", result.status
    print("MTN detail parser self-test: PASS")
    return 0


def load_rolls(limit: int) -> list[StudentResult]:
    rows = []
    for row in itertools.islice(parse_mtn(RAW_PDF), limit):
        if row.roll_no not in {r.roll_no for r in rows}:
            rows.append(row)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--no-resume", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return self_test()

    started = time.time()
    done = 0
    if STATE.exists() and not args.no_resume:
        done = int(json.loads(STATE.read_text()).get("done", 0))

    print(f"[MTN] loading first {args.limit} gazette rows (resume after {done})", flush=True)
    gazette_rows = load_rolls(args.limit)
    crawler = MTNDetailCrawler()
    store = CsvStore(CSV_DIR, filename=CSV_NAME)

    enriched: list[StudentResult] = []
    failures: list[dict] = []
    mismatches: list[dict] = []
    saved = 0
    try:
        for i, base in enumerate(gazette_rows, 1):
            if i <= done:
                continue
            try:
                detail = crawler.parse(base.roll_no, crawler.fetch(base.roll_no))
                if detail is not None:
                    for f in ("name", "father_name", "institution"):
                        if getattr(detail, f) not in (None, ""):
                            setattr(base, f, getattr(detail, f))
                    if detail.obtained_marks is not None:
                        base.obtained_marks = detail.obtained_marks
                    if detail.status:
                        base.status = detail.status
                    base.subjects = detail.subjects
                    if base.obtained_marks and detail.obtained_marks:
                        if abs(base.obtained_marks - detail.obtained_marks) > 2:
                            mismatches.append({
                                "roll_no": base.roll_no,
                                "gazette_total": base.obtained_marks,
                                "subject_sum": detail.obtained_marks,
                            })
                else:
                    failures.append({"roll_no": base.roll_no, "reason": "no result card"})
            except Exception as exc:
                failures.append({
                    "roll_no": base.roll_no,
                    "reason": f"{type(exc).__name__}: {exc}",
                })
                # A solver failure means later rolls will fail too - stop early.
                msg = str(exc).lower()
                if "captcha" in msg or "solver" in msg or "blocked" in msg:
                    print(f"[MTN] stopping early on solver/CAPTCHA failure: {exc}", flush=True)
                    break
            enriched.append(base)
            if len(enriched) >= 10:
                store.save(enriched)
                saved += len(enriched)
                enriched = []
                done = i
                STATE.write_text(json.dumps({"done": done}))
                print(f"[MTN] saved {saved}/{len(gazette_rows)} rolls", flush=True)
        if enriched:
            store.save(enriched)
            saved += len(enriched)
            done = len(gazette_rows)
            STATE.write_text(json.dumps({"done": done}))
    finally:
        store.close()
        solver_report = getattr(crawler.solver, "report", lambda: {})()
        crawler.close()

    elapsed = time.time() - started
    report = {
        "timestamp": datetime.now().isoformat(),
        "board": "MTN",
        "requested_rolls": len(gazette_rows),
        "saved_rolls": saved,
        "subject_rows_written": sum(len(r.subjects) for r in gazette_rows[:done]),
        "failures": failures,
        "total_vs_subject_sum_mismatches": mismatches,
        "solver_report": solver_report,
        "elapsed_seconds": round(elapsed, 1),
        "seconds_per_roll": round(elapsed / max(saved, 1), 2),
        "csv_path": str(CSV_DIR / CSV_NAME),
    }
    REPORT.write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps({
        "saved_rolls": saved,
        "failures": len(failures),
        "mismatches": len(mismatches),
        "seconds_per_roll": report["seconds_per_roll"],
        "solver_report": solver_report,
        "report": str(REPORT),
    }, indent=2))
    return 0 if saved and not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
