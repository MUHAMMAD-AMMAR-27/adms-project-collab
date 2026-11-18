"""Base class for boards that only offer a "type your roll number" search page.

A subclass only has to say HOW to ask for one roll number (fetch) and HOW to read
the answer (parse). The base class handles the loop, politeness delay, skipping
empty roll numbers, and resuming after a crash (checkpoint file).
"""
import json
import time
from pathlib import Path

import requests
from typing import Iterator

from bs4 import BeautifulSoup

from bise.http import PoliteSession
from bise.models import StudentResult

STATE_DIR = Path(__file__).resolve().parents[2] / "data" / "state"


class LookupCrawler:
    code = ""               # board code, e.g. "PSH"
    delay = 1.5             # seconds between requests
    verify_tls = True
    max_misses = 200        # stop after this many roll numbers in a row return nothing

    def __init__(self):
        self.http = PoliteSession(delay=self.delay, verify=self.verify_tls)
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.state_file = STATE_DIR / f"{self.code}.json"

    # ---- to implement per board ------------------------------------------
    def fetch(self, roll_no: str) -> str:
        raise NotImplementedError

    def parse(self, roll_no: str, html: str) -> StudentResult | None:
        raise NotImplementedError

    # ---- shared helpers -------------------------------------------------
    @staticmethod
    def soup(html: str) -> BeautifulSoup:
        return BeautifulSoup(html, "lxml")

    def _fetch_retry(self, roll_no: str, tries: int = 5) -> str:
        """Board servers sometimes drop a connection; wait and try again
        (30s, 60s, 90s, ...) instead of crashing the whole run."""
        for attempt in range(tries):
            try:
                return self.fetch(roll_no)
            except (requests.ConnectionError, requests.Timeout) as e:
                if attempt == tries - 1:
                    raise
                wait = 30 * (attempt + 1)
                print(f"[{self.code}] roll {roll_no}: {type(e).__name__}, retrying in {wait}s", flush=True)
                time.sleep(wait)

    def _load_state(self) -> int | None:
        if self.state_file.exists():
            return json.loads(self.state_file.read_text())["last_roll"]
        return None

    def _save_state(self, roll: int) -> None:
        self.state_file.write_text(json.dumps({"last_roll": roll}))

    def crawl(self, start: int, end: int, resume: bool = True) -> Iterator[StudentResult]:
        last = self._load_state() if resume else None
        if last is not None and start <= last < end:
            start = last + 1
        misses = 0
        for roll in range(start, end + 1):
            result = self.parse(str(roll), self._fetch_retry(str(roll)))
            self._save_state(roll)
            if result is None:
                misses += 1
                if misses >= self.max_misses:
                    print(f"[{self.code}] {misses} empty roll numbers in a row - stopping at {roll}")
                    return
                continue
            misses = 0
            yield result
