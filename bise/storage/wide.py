"""Result-sheet layout shared by the Excel and TXT stores: one row per student and,
for every subject, its own columns next to the student's details:

  roll_no | name | ... | status | ENGLISH Total | ENGLISH Obtained | ENGLISH Grade | URDU Total | ...

Different groups take different subjects, so the subject columns are the union of all
subjects seen (blank where a student did not take that subject). A column that is empty
for every student (e.g. a board that gives no grades) is left out.
"""
from bise.max_marks import subject_max
from bise.models import StudentResult

BASE = StudentResult.COLUMNS
PARTS = (" Total", " Obtained", " Grade")


def record(r: StudentResult) -> dict:
    rec = dict(zip(BASE, r.row()))
    for s in r.subjects:
        rec[s.subject + " Total"] = s.total
        rec[s.subject + " Obtained"] = s.obtained
        rec[s.subject + " Grade"] = s.grade or None
    return rec


def from_header(header) -> list[str]:
    """Subject names in column order. A bare subject column (earlier layout) means
    obtained marks."""
    subjects = []
    for h in header[len(BASE):]:
        if not h:
            continue
        name = next((h[:-len(p)] for p in PARTS if h.endswith(p)), h)
        if name not in subjects:
            subjects.append(name)
    return subjects


def normalise(rec: dict, subjects: list[str]) -> dict:
    """Rename legacy bare subject columns to '<subject> Obtained' and fill in any
    missing maximum marks from the official scheme (bise.max_marks)."""
    board = rec.get("board") or ""
    for s in subjects:
        if s in rec:
            rec.setdefault(s + " Obtained", rec.pop(s))
        if rec.get(s + " Obtained") not in (None, "") and rec.get(s + " Total") in (None, ""):
            rec[s + " Total"] = subject_max(board, s)
    return rec


def header(records: list[dict], subjects: list[str]) -> list[str]:
    cols = [s + p for s in subjects for p in PARTS
            if any(rec.get(s + p) not in (None, "") for rec in records)]
    return list(BASE) + cols


def merge(records: dict, subjects: list[str], results: list[StudentResult]) -> None:
    for r in results:
        records[r.roll_no] = record(r)        # a re-crawled student replaces the old row
        for s in r.subjects:
            if s.subject not in subjects:
                subjects.append(s.subject)
