#!/usr/bin/env python3
"""Enrich SGD 2026 subject marks from the official result-card endpoint.

This tool deliberately does NOT find, guess, scrape or harvest B-Form numbers.
The only source of B-Forms is a file the caller supplies, and the caller must
explicitly confirm that every row was provided with the student's/parent's
consent or under an authorized board/institution agreement.

Input CSV columns (extra columns are ignored)::

    roll_no,bform
    621166,XXXXXXXXXXXXX

The official endpoint returns an HTML result-card partial. This script saves
only the parsed subject marks into data/output/csv/sargodha.csv (wide layout).
No personal data is logged, and raw HTML is never stored unless --raw-dir is
given explicitly.
"""
from __future__ import annotations

import argparse
import csv
import random
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bise.models import StudentResult, SubjectMark
from bise.storage.csv_store import CsvStore
from bise.storage import wide

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "data/output/csv/sargodha.csv"
ENDPOINT = "https://results.bisesargodha.edu.pk/OnlineResults/GetStudentResult"
REFERER = "https://results.bisesargodha.edu.pk/OnlineResults/OnlineResults"

NO_RECORD = (
    "no record found",
    "server error occurred",
    "invalid roll number",
    "result is not available",
)

# Row labels that are never subjects.
SKIP_LABELS = (
    "total", "grand total", "subject", "marks", "roll", "name", "father",
    "institution", "result", "remarks", "grade", "date", "signature",
    "candidate", "notification", "position", "group", "session", "year",
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/125.0 Safari/537.36",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": REFERER,
    "Accept": "text/html, */*; q=0.01",
}


def _int(value) -> int | None:
    if isinstance(value, int):
        return value
    if value is None:
        return None
    v = str(value).strip().replace(",", "")
    return int(v) if re.fullmatch(r"\d+", v) else None


def is_no_record(html: str) -> bool:
    text = html.lower()
    return any(phrase in text for phrase in NO_RECORD)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_subjects(html: str) -> list[SubjectMark]:
    """Best-effort extraction of subject rows from the result-card partial.

    Handles both simple (subject, max, obtained, grade) tables and practical
    tables (theory max/obt + practical max/obt + total max/obt + grade).
    """
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, SubjectMark] = {}

    for tr in soup.find_all("tr"):
        cells = [_clean(c.get_text(" ", strip=True)) for c in tr.find_all(["td", "th"])]
        cells = [c for c in cells if c]
        if len(cells) < 3:
            continue

        label = cells[0].strip(" :.-")
        low = label.lower()
        if not label or any(word in low for word in SKIP_LABELS):
            continue
        # Subject labels are mostly letters, spaces and common punctuation.
        if len(label) > 70 or re.fullmatch(r"[\d\s.:/\-]+", label):
            continue

        numbers = [_int(c) for c in cells[1:]]
        numbers = [n for n in numbers if n is not None]
        if len(numbers) < 2:
            continue
        # Ignore long identifier-like numbers (roll/CNIC etc.).
        numbers = [n for n in numbers if n <= 2000]
        if len(numbers) < 2:
            continue

        total, obtained = numbers[-2], numbers[-1]
        if total <= 0 or obtained > total:
            # In practical-table layouts the final pair is (total, obtained),
            # but keep a fallback for cards that only print obtained marks.
            if len(numbers) >= 3 and numbers[-1] <= numbers[-3]:
                total, obtained = numbers[-3], numbers[-1]
            else:
                total, obtained = None, numbers[-1]

        grade = next((c for c in reversed(cells[1:]) if c and _int(c) is None), None)
        if grade and len(grade) > 8:
            grade = None

        found[label] = SubjectMark(label, total, obtained, grade)

    return list(found.values())


def parse_card(html: str) -> tuple[str, str, list[SubjectMark]]:
    """Return (name, father_name, subjects) from an official result partial."""
    if is_no_record(html):
        return "", "", []
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" | ", strip=True)

    def after(label: str) -> str:
        m = re.search(rf"\b{re.escape(label)}\s*\|?\s*([^|]+)", text, re.I)
        return _clean(m.group(1)) if m else ""

    return after("Name"), after("Father Name") or after("S/D of"), parse_subjects(html)


def read_consent(path: Path, limit: int) -> list[tuple[str, str]]:
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        head = {h.strip().lower(): h for h in (reader.fieldnames or [])}
        if "roll_no" not in head or "bform" not in head:
            raise SystemExit("consent CSV needs columns: roll_no,bform")
        for raw in reader:
            roll = _clean(raw.get(head["roll_no"]))
            bform = _clean(raw.get(head["bform"])).upper()
            if not roll.isdigit() or len(bform) < 13:
                print(f"skip malformed row for roll {roll!r}", file=sys.stderr)
                continue
            rows.append((roll, bform))
            if len(rows) >= limit:
                break
    return rows


def _record_to_result(rec: dict, subjects: list[str]) -> StudentResult:
    values = {c: rec.get(c) for c in StudentResult.COLUMNS}
    # CsvStore loads numeric-looking CSV cells as ints, but roll_no is a key.
    values["roll_no"] = str(values.get("roll_no") or "")
    marks = []
    for name in subjects:
        total, obtained, grade = (rec.get(name + p) for p in wide.PARTS)
        if obtained in (None, "") and total in (None, "") and grade in (None, ""):
            continue
        marks.append(SubjectMark(name, _int(total), _int(obtained), grade or None))
    return StudentResult(**values, subjects=marks)


def enrich(csv_path: Path, pairs: list[tuple[str, str]], *, year: int, session: int,
           delay: float, raw_dir: Path | None, refresh: bool) -> dict:
    store = CsvStore(csv_path.parent, csv_path.name)
    subjects = list(store._subjects)
    stats = {"attempted": 0, "found": 0, "no_record": 0, "error": 0, "skipped": 0}

    with requests.Session() as http:
        http.headers.update(HEADERS)
        for roll, bform in pairs:
            existing = store._records.get(roll)
            if existing and not refresh and any(
                k.endswith(" Obtained") and existing.get(k) not in (None, "")
                for k in existing
            ):
                stats["skipped"] += 1
                continue

            stats["attempted"] += 1
            try:
                response = http.post(
                    ENDPOINT,
                    data={
                        "examLevel": "SSC",
                        "examYear": str(year),
                        "examSession": str(session),
                        "rollNo": roll,
                        "bForm": bform,
                    },
                    timeout=30,
                )
                html = response.text
            except requests.RequestException:
                stats["error"] += 1
                continue

            if raw_dir is not None:
                raw_dir.mkdir(parents=True, exist_ok=True)
                (raw_dir / f"{roll}.html").write_text(html, encoding="utf-8")

            if response.status_code != 200 or is_no_record(html):
                stats["no_record"] += 1
                continue

            name, father, new_marks = parse_card(html)
            if not new_marks:
                stats["no_record"] += 1
                continue

            result = _record_to_result(existing or {}, subjects) if existing else StudentResult(
                "SGD", year, "SSC Annual", roll)
            result.name = name or result.name
            result.father_name = father or result.father_name
            by_name = {s.subject: s for s in result.subjects}
            for mark in new_marks:
                by_name[mark.subject] = mark
            result.subjects = list(by_name.values())
            for mark in new_marks:
                if mark.subject not in subjects:
                    subjects.append(mark.subject)
            store.save([result])
            stats["found"] += 1

            if delay:
                time.sleep(delay + random.uniform(0, delay * 0.4))

    store.write()
    return stats


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--consent-file", required=True, type=Path,
                   help="CSV of roll_no,bform supplied with consent/authorization")
    p.add_argument("--confirm-consent", action="store_true",
                   help="required acknowledgement that the B-Forms were lawfully supplied")
    p.add_argument("--csv", type=Path, default=CSV_PATH)
    p.add_argument("--year", type=int, default=2026)
    p.add_argument("--session", type=int, default=1)
    p.add_argument("--delay", type=float, default=3.0, help="base seconds between lookups")
    p.add_argument("--limit", type=int, default=100, help="maximum consented rows to process")
    p.add_argument("--refresh", action="store_true", help="re-query already enriched rows")
    p.add_argument("--raw-dir", type=Path, default=None,
                   help="optional directory for raw result HTML (contains personal data)")
    args = p.parse_args()

    if not args.confirm_consent:
        raise SystemExit("refusing to run: pass --confirm-consent and supply B-Forms lawfully")
    if args.limit < 1 or args.limit > 1000:
        raise SystemExit("--limit must be between 1 and 1000")
    if not args.consent_file.exists():
        raise SystemExit(f"consent file not found: {args.consent_file}")
    if not args.csv.exists():
        raise SystemExit(f"result CSV not found: {args.csv}")

    pairs = read_consent(args.consent_file, args.limit)
    if not pairs:
        raise SystemExit("no valid roll/bform rows in consent file")

    stats = enrich(args.csv, pairs, year=args.year, session=args.session,
                   delay=args.delay, raw_dir=args.raw_dir, refresh=args.refresh)
    print("attempted={attempted} found={found} no_record={no_record} "
          "error={error} skipped={skipped}".format(**stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
