"""Sends each board's results to the storage its region requires."""
from pathlib import Path

from bise.models import StudentResult

OUT = Path(__file__).resolve().parents[2] / "data" / "output"

REGION_STORAGE = {
    "Punjab": "access", "Federal": "access",
    "KPK": "txt",
    "Sindh": "mysql",
    "AJK": "excel", "Balochistan": "excel",
}

BOARD_ACCESS_DB = {
    "BWP": "bahawalpur_matric_results.accdb",
}

# Boards whose output overrides the regional default.
BOARD_CSV_FILE = {
    "MTN": "multan.csv",
    "SGD": "sargodha.csv",
}

# Human-readable storage kind used in progress messages.
BOARD_STORAGE = {
    "MTN": "csv",
    "SGD": "csv",
}


def make_store(region: str, board_code: str | None = None):
    if board_code in BOARD_CSV_FILE:
        from bise.storage.csv_store import CsvStore
        return CsvStore(OUT / "csv", filename=BOARD_CSV_FILE[board_code])
    kind = REGION_STORAGE[region]
    if kind == "access":
        from bise.storage.access_store import AccessStore
        filename = BOARD_ACCESS_DB.get(board_code, "punjab_federal_matric_results.accdb") if board_code else "punjab_federal_matric_results.accdb"
        return AccessStore(OUT / "access", filename=filename)
    if kind == "txt":
        from bise.storage.txt_store import TxtStore
        return TxtStore(OUT / "txt")
    if kind == "mysql":
        from bise.storage.mysql_store import MySQLStore
        return MySQLStore()
    from bise.storage.excel_store import ExcelStore
    return ExcelStore(OUT / "excel")
