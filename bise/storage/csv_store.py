"""BISE Multan -> a single CSV file in data/output/csv/.

Uses the same wide result-sheet layout as the TXT and Excel stores: one row per
student, with Total / Obtained / Grade columns for each subject (see wide.py).
Existing rows are replaced by roll number, so re-runs never duplicate students.
"""
import csv
from pathlib import Path

from bise.models import StudentResult
from bise.storage import wide


def _num(value: str):
    return int(value) if value.isdigit() else (None if value in ("", "None") else value)


class CsvStore:
    def __init__(self, out_dir: Path, filename: str = "multan.csv"):
        out_dir.mkdir(parents=True, exist_ok=True)
        self.path = out_dir / filename
        self._records, self._subjects = self._load()

    def _load(self) -> tuple[dict, list]:
        records, subjects = {}, []
        if not self.path.exists():
            return records, subjects
        with self.path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            head = reader.fieldnames or []
            subjects = wide.from_header(head)
            for row in reader:
                rec = {h: _num(v) for h, v in row.items() if h is not None}
                if rec.get("roll_no") is not None:
                    records[str(rec["roll_no"])] = rec
        for rec in records.values():
            wide.normalise(rec, subjects)
        return records, subjects

    def save(self, results: list[StudentResult]) -> None:
        if not results:
            return
        for r in results:
            old = self._records.get(r.roll_no)
            if (old and not r.subjects
                    and any(k.endswith(" Obtained") and old.get(k) not in (None, "")
                            for k in old)):
                # A gazette-only pass must not wipe subject marks already fetched
                # for this student by a detail pass.
                continue
            self._records[r.roll_no] = wide.record(r)
            for s in r.subjects:
                if s.subject not in self._subjects:
                    self._subjects.append(s.subject)
        self.write()

    def write(self) -> None:
        head = wide.header(list(self._records.values()), self._subjects)
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=head)
            writer.writeheader()
            for rec in self._records.values():
                writer.writerow({h: "" if rec.get(h) is None else rec.get(h) for h in head})
        tmp.replace(self.path)                 # never leave a half-written CSV

    def close(self) -> None:
        pass
