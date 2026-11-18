"""Bring already-stored results up to the current layout and fill in missing
subject maximum marks (see bise/max_marks.py).

    .venv/bin/python tools/finalize.py AJK MKD      # just these boards
    .venv/bin/python tools/finalize.py              # every active board

Run it only for boards whose crawl has finished (the stores rewrite whole files).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from bise.boards.registry import ACTIVE, BOARDS  # noqa: E402
from bise.max_marks import subject_max  # noqa: E402
from bise.storage.router import OUT, REGION_STORAGE  # noqa: E402


def fix_file(store, board):
    path = store._path(board)
    if not path.exists():
        print(f"[{board}] no file yet")
        return
    records, subjects = store._load(path)          # _load converts layout + fills maximums
    store.write(path, list(records.values()), subjects)
    print(f"[{board}] {path.name}: {len(records)} students, {len(subjects)} subjects")


def fix_db(conn, board, q):
    """Databases: fill subject_marks.total where missing; FBISE total = sum of papers."""
    cur = conn.cursor()
    cur.execute(f"SELECT roll_no, subject FROM subject_marks WHERE board={q} AND total IS NULL", [board])
    rows = cur.fetchall()
    for roll, subj in rows:
        m = subject_max(board, subj)
        if m:
            cur.execute(f"UPDATE subject_marks SET total={q} WHERE board={q} AND roll_no={q} AND subject={q}",
                        [m, board, roll, subj])
    # still missing (e.g. a failed RWP paper shows no percentile): use the maximum the
    # same board gives that subject for other students
    cur.execute(f"SELECT subject, total, COUNT(*) FROM subject_marks WHERE board={q} "
                f"AND total IS NOT NULL GROUP BY subject, total", [board])
    usual = {}
    for subj, total, n in cur.fetchall():
        if n > usual.get(subj, (0, 0))[1]:
            usual[subj] = (total, n)
    cur.execute(f"SELECT roll_no, subject FROM subject_marks WHERE board={q} AND total IS NULL", [board])
    for roll, subj in cur.fetchall():
        if subj in usual:
            cur.execute(f"UPDATE subject_marks SET total={q} WHERE board={q} AND roll_no={q} AND subject={q}",
                        [usual[subj][0], board, roll, subj])
    if board == "FED":
        cur.execute(f"SELECT roll_no, SUM(total), COUNT(*), COUNT(total) FROM subject_marks "
                    f"WHERE board={q} GROUP BY roll_no", [board])
        for roll, total, n, n_total in cur.fetchall():
            if n == n_total:
                cur.execute(f"UPDATE results SET total_marks={q} WHERE board={q} AND roll_no={q}",
                            [int(total), board, roll])
    try:
        conn.commit()
    except Exception:
        pass                                        # UCanAccess autocommits
    print(f"[{board}] filled {len(rows)} missing subject maximums")


def main():
    load_dotenv(ROOT / ".env")
    codes = [c.upper() for c in sys.argv[1:]] or [b.code for b in ACTIVE]
    for code in codes:
        kind = REGION_STORAGE[BOARDS[code].region]
        if kind == "excel":
            from bise.storage.excel_store import ExcelStore
            fix_file(ExcelStore(OUT / "excel"), code)
        elif kind == "txt":
            from bise.storage.txt_store import TxtStore
            fix_file(TxtStore(OUT / "txt"), code)
        elif kind == "mysql":
            from bise.storage.mysql_store import MySQLStore
            s = MySQLStore()
            fix_db(s.conn, code, "%s")
            s.close()
        else:
            from bise.storage.access_store import AccessStore
            s = AccessStore(OUT / "access")
            fix_db(s.conn, code, "?")
            s.close()


if __name__ == "__main__":
    main()
