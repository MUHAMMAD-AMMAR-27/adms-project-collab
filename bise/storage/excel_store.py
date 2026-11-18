"""AJK + Balochistan boards -> Excel workbooks laid out like a result sheet
(one row per student, Total / Obtained / Grade columns for every subject - see wide.py)."""
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from bise.models import StudentResult
from bise.storage import wide

HEAD_FILL = PatternFill("solid", fgColor="DDEBF7")
SUBJ_FILLS = (PatternFill("solid", fgColor="FFF2CC"), PatternFill("solid", fgColor="E2EFDA"))


class ExcelStore:
    def __init__(self, out_dir: Path):
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, board: str) -> Path:
        return self.out_dir / f"{board}_matric_results.xlsx"

    @staticmethod
    def _load(path: Path) -> tuple[dict, list]:
        """Existing workbook -> ({roll_no: record}, subjects). Also reads the first
        layout (sheet "Results" + a separate sheet "Subjects", one row per subject)."""
        records, subjects = {}, []
        if not path.exists():
            return records, subjects
        wb = load_workbook(path, read_only=True)
        rows = wb["Results"].iter_rows(values_only=True)
        head = next(rows, None) or ()
        for row in rows:
            rec = {h: v for h, v in zip(head, row) if h is not None}
            if rec.get("roll_no") is not None:
                records[str(rec["roll_no"])] = rec
        subjects = wide.from_header(head)
        if "Subjects" in wb.sheetnames:
            srows = wb["Subjects"].iter_rows(values_only=True)
            next(srows, None)
            for _board, roll, subj, total, obtained, grade in srows:
                rec = records.get(str(roll))
                if rec is None or subj is None:
                    continue
                rec[subj + " Total"], rec[subj + " Obtained"], rec[subj + " Grade"] = total, obtained, grade
                if subj not in subjects:
                    subjects.append(subj)
        wb.close()
        for rec in records.values():
            wide.normalise(rec, subjects)
        return records, subjects

    def save(self, results: list[StudentResult]) -> None:
        by_board: dict[str, list[StudentResult]] = {}
        for r in results:
            by_board.setdefault(r.board, []).append(r)
        for board, rows in by_board.items():
            path = self._path(board)
            records, subjects = self._load(path)
            wide.merge(records, subjects, rows)
            self.write(path, list(records.values()), subjects)

    @staticmethod
    def write(path: Path, records: list[dict], subjects: list[str]) -> None:
        head = wide.header(records, subjects)
        wb = Workbook()
        ws = wb.active
        ws.title = "Results"
        ws.append(head)
        for rec in records:
            ws.append([rec.get(h) for h in head])
        nbase = len(wide.BASE)
        subj_index = {s: k for k, s in enumerate(subjects)}
        for i, cell in enumerate(ws[1], start=1):
            cell.font = Font(bold=True)
            cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
            if i <= nbase:
                cell.fill = HEAD_FILL
            else:                                   # alternate colours per subject
                name = wide.from_header(list(wide.BASE) + [cell.value])[0]
                cell.fill = SUBJ_FILLS[subj_index.get(name, 0) % 2]
            ws.column_dimensions[get_column_letter(i)].width = 11 if i > nbase else 18
        ws.row_dimensions[1].height = 48
        ws.freeze_panes = "F2"                      # keep roll no + name visible
        tmp = path.with_suffix(".tmp.xlsx")
        wb.save(tmp)
        tmp.replace(path)                           # never leave a half-written file

    def close(self) -> None:
        pass
