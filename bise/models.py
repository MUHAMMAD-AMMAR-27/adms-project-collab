"""The one data shape every crawler produces, no matter which board it reads."""
from dataclasses import dataclass, field, asdict


@dataclass
class SubjectMark:
    subject: str
    total: int | None = None      # maximum marks for the subject
    obtained: int | None = None   # marks the student got ("ABS" -> None)
    grade: str | None = None


@dataclass
class StudentResult:
    board: str                    # short code, e.g. "LHR"
    year: int
    exam: str                     # "SSC Annual" (Matric)
    roll_no: str
    name: str = ""
    father_name: str = ""
    group: str = ""               # Science / Arts / Computer ...
    institution: str = ""
    total_marks: int | None = None
    obtained_marks: int | None = None
    grade: str = ""
    status: str = ""              # PASS / FAIL / Result Later ...
    subjects: list[SubjectMark] = field(default_factory=list)

    # Flat columns used by every storage backend (subjects stored separately).
    COLUMNS = ("board", "year", "exam", "roll_no", "name", "father_name", "group",
               "institution", "total_marks", "obtained_marks", "grade", "status")

    # Column sizes used by the Access and MySQL schemas; longer text is cut to fit.
    WIDTHS = {"name": 120, "father_name": 120, "group": 60, "institution": 200,
              "grade": 10, "status": 40}

    def row(self) -> tuple:
        d = asdict(self)
        return tuple(d[c][:self.WIDTHS[c]] if c in self.WIDTHS and isinstance(d[c], str) else d[c]
                     for c in self.COLUMNS)

    def subject_rows(self) -> list[tuple]:
        return [(self.board, self.roll_no, s.subject[:80], s.total, s.obtained, (s.grade or '')[:10] or None)
                for s in self.subjects]
