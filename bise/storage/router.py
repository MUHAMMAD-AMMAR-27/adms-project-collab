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


def make_store(region: str):
    kind = REGION_STORAGE[region]
    if kind == "access":
        from bise.storage.access_store import AccessStore
        return AccessStore(OUT / "access")
    if kind == "txt":
        from bise.storage.txt_store import TxtStore
        return TxtStore(OUT / "txt")
    if kind == "mysql":
        from bise.storage.mysql_store import MySQLStore
        return MySQLStore()
    from bise.storage.excel_store import ExcelStore
    return ExcelStore(OUT / "excel")
