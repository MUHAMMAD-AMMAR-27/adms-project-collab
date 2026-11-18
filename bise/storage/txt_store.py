"""KPK boards -> plain .txt files (tab-separated, one file per board), laid out like a
result sheet: one line per student, Total / Obtained / Grade columns for every subject
(see wide.py)."""
import re
from pathlib import Path

from bise.models import StudentResult
from bise.storage import wide

OLD_SUBJECT = re.compile(r"^(.*)=(\w+)/(\w+)$")       # earlier layout: "English (E-I)=72/75"


def _num(v: str):
    return int(v) if v.isdigit() else (None if v in ("", "None") else v)


class TxtStore:
    def __init__(self, out_dir: Path):
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, board: str) -> Path:
        return self.out_dir / f"{board}_matric_results.txt"

    @staticmethod
    def _load(path: Path) -> tuple[dict, list]:
        records, subjects = {}, []
        if not path.exists():
            return records, subjects
        lines = path.read_text(encoding="utf-8").splitlines()
        if not lines:
            return records, subjects
        head = lines[0].split("\t")
        old = head[-1] == "subjects"
        if not old:
            subjects = wide.from_header(head)
        for line in lines[1:]:
            cells = line.split("\t")
            rec = {h: _num(v) for h, v in zip(head, cells)}
            rec["roll_no"] = str(rec["roll_no"])
            if old:
                for part in filter(None, (rec.pop("subjects", None) or "").split("; ")):
                    m = OLD_SUBJECT.match(part)
                    if not m:
                        continue
                    subj = m.group(1)
                    rec[subj + " Obtained"], rec[subj + " Total"] = _num(m.group(2)), _num(m.group(3))
                    if subj not in subjects:
                        subjects.append(subj)
            records[rec["roll_no"]] = rec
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
        out = ["\t".join(head)]
        for rec in records:
            out.append("\t".join("" if rec.get(h) is None else str(rec.get(h)) for h in head))
        tmp = path.with_suffix(".tmp")
        tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
        tmp.replace(path)

    def close(self) -> None:
        pass
