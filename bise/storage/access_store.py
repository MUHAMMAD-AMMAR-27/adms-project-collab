"""Punjab + Federal boards -> MS Access (.accdb).

* Windows with the "Microsoft Access Database Engine" installed: uses pyodbc.
* Linux / macOS: uses the free UCanAccess JDBC driver through Java
  (run tools/setup_ucanaccess.sh once to fetch the driver jars).
"""
import glob
import sys
from pathlib import Path

from bise.models import StudentResult

ROOT = Path(__file__).resolve().parents[2]
JAR_DIR = ROOT / "lib" / "ucanaccess"

SCHEMA = [
    """CREATE TABLE results (
        board VARCHAR(10), [year] INTEGER, exam VARCHAR(40), roll_no VARCHAR(20),
        name VARCHAR(120), father_name VARCHAR(120), [group] VARCHAR(60),
        institution VARCHAR(200), total_marks INTEGER, obtained_marks INTEGER,
        grade VARCHAR(10), status VARCHAR(40),
        CONSTRAINT pk_results PRIMARY KEY (board, [year], roll_no))""",
    """CREATE TABLE subject_marks (
        board VARCHAR(10), roll_no VARCHAR(20), subject VARCHAR(80),
        total INTEGER, obtained INTEGER, grade VARCHAR(10))""",
]


def _patch_jaydebeapi_nulls(jaydebeapi):
    """JayDeBeApi passes Python None to setObject(), which the Java side rejects.
    Use setNull() for None values instead."""
    if getattr(jaydebeapi, "_null_patched", False):
        return

    def _set_stmt_parms(self, prep_stmt, parameters):
        import jpype
        types = jpype.JClass("java.sql.Types")
        for i, value in enumerate(parameters):
            if value is None:
                prep_stmt.setNull(i + 1, types.NULL)
            else:
                prep_stmt.setObject(i + 1, value)

    jaydebeapi.Cursor._set_stmt_parms = _set_stmt_parms
    jaydebeapi._null_patched = True


def _connect(path: Path):
    if sys.platform == "win32":
        import pyodbc  # pip install pyodbc
        if not path.exists():
            raise FileNotFoundError(
                f"{path} missing: on Windows create an empty .accdb in Access first.")
        return pyodbc.connect(
            rf"DRIVER={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};")
    import jaydebeapi
    _patch_jaydebeapi_nulls(jaydebeapi)
    jars = glob.glob(str(JAR_DIR / "*.jar"))
    if not jars:
        raise RuntimeError("UCanAccess jars not found - run tools/setup_ucanaccess.sh")
    url = f"jdbc:ucanaccess://{path};newDatabaseVersion=V2010;immediatelyReleaseResources=true"
    return jaydebeapi.connect("net.ucanaccess.jdbc.UcanaccessDriver", url, ["", ""], jars)


class AccessStore:
    def __init__(self, out_dir: Path, filename: str = "punjab_federal_matric_results.accdb"):
        out_dir.mkdir(parents=True, exist_ok=True)
        self.path = out_dir / filename
        self.conn = _connect(self.path)
        cur = self.conn.cursor()
        for stmt in SCHEMA:
            try:
                cur.execute(stmt)
            except Exception as e:  # table already exists
                if "exist" not in str(e).lower():
                    raise
        self.conn.commit()

    def save(self, results: list[StudentResult]) -> None:
        cur = self.conn.cursor()
        cols = ", ".join(f"[{c}]" for c in StudentResult.COLUMNS)
        ph = ", ".join(["?"] * len(StudentResult.COLUMNS))
        for r in results:
            cur.execute("DELETE FROM results WHERE board=? AND [year]=? AND roll_no=?",
                        (r.board, r.year, r.roll_no))
            cur.execute("DELETE FROM subject_marks WHERE board=? AND roll_no=?",
                        (r.board, r.roll_no))
            cur.execute(f"INSERT INTO results ({cols}) VALUES ({ph})", r.row())
            for s in r.subject_rows():
                cur.execute("INSERT INTO subject_marks VALUES (?,?,?,?,?,?)", s)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
