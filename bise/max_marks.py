"""Maximum marks per subject for boards whose result page shows only obtained marks.

The numbers come from the official marks schemes, and were checked against our data:

* FBISE (FED) - FBISE Scheme of Studies (SSC 2006 scheme and Inclusive Scheme 2024):
  every paper is 75 (English, Urdu, Maths, Physics, Chemistry, Biology/Computer, General
  Science, ...; theory + practical together), except the compulsory Islamiyat, Pakistan
  Studies and Translation of Holy Quran: 50 per paper, or 100 when the subject is a single
  paper (2024 scheme). So old-scheme students total 1100, new-scheme students 1200.
* KPK boards (ATD) - same KPK scheme that BISE Malakand prints on its result cards
  (checked on 994 Malakand students): 75 per paper, 50 for Islamiyat (compulsory),
  Mutaliae-e-Quran and Pakistan Studies.
* AJK - 150 per subject, 100 for Islamiyat, Pakistan Studies and Fehmul Quran
  (adds up to the board's own TOTAL_MARKS for 999 of 1000 students).

Values the board itself publishes are never overwritten.
"""
import re

FIFTY = re.compile(r"ISLAMIYAT|ISLAMIAT|PAK(ISTAN|\.)?\s*STUDIES|QURAN|MUTALIA", re.I)
ELECTIVE = re.compile(r"ISLAMIC STUDIES|ISLAMIYAT \(ELECTIVE\)|ELECTIVE", re.I)
PAPER = re.compile(r"(-\s*I{1,2}\b|\bI{1,2}\s*$|\(.*-I{1,2}\))", re.I)   # "ENGLISH - I", "URDU-II"


def subject_max(board: str, subject: str) -> int | None:
    small = bool(FIFTY.search(subject)) and not ELECTIVE.search(subject)
    if board == "AJK":
        return 100 if small else 150
    if board in ("ATD", "BNU"):
        return 50 if small else 75
    if board == "FED":
        if small:
            return 50 if PAPER.search(subject) else 100
        return 75
    return None


def fill(result) -> None:
    """Fill in missing subject maximums and, for FBISE, the student's real total."""
    for s in result.subjects:
        if s.total is None:
            s.total = subject_max(result.board, s.subject)
    if result.board == "FED" and result.subjects and all(s.total for s in result.subjects):
        result.total_marks = sum(s.total for s in result.subjects)
