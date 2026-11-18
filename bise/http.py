"""A polite HTTP client: browser-like headers, retries, and a minimum delay between
requests so we never hammer a board's server."""
import time
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")


class PoliteSession(requests.Session):
    def __init__(self, delay: float = 1.5, verify: bool = True):
        super().__init__()
        self.delay = delay
        self.verify = verify
        self._last = 0.0
        self.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9",
                             "Accept": "text/html,application/xhtml+xml,application/pdf,*/*"})
        retry = Retry(total=4, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504))
        self.mount("http://", HTTPAdapter(max_retries=retry))
        self.mount("https://", HTTPAdapter(max_retries=retry))

    def request(self, *args, **kwargs):
        wait = self.delay - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        kwargs.setdefault("timeout", 60)
        try:
            return super().request(*args, **kwargs)
        finally:
            self._last = time.monotonic()

    def download(self, url: str, dest: Path) -> Path:
        """Download once; re-runs reuse the file already on disk."""
        if dest.exists() and dest.stat().st_size > 0:
            return dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        with self.get(url, stream=True, timeout=600) as r:
            r.raise_for_status()
            with tmp.open("wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
        tmp.rename(dest)
        return dest
