"""Command-line entry point.

Examples
    python crawl.py list                       # show the 20 boards
    python crawl.py run RWP HYD                # crawl gazette boards
    python crawl.py run PSH --from 100001 --to 100500
    python crawl.py run --all
    python crawl.py run HYD --pages 0-5        # quick test on a few PDF pages
"""
import argparse
import itertools
import sys
from pathlib import Path

from dotenv import load_dotenv

from bise import max_marks
from bise.captcha import CaptchaError
from bise.boards.registry import ACTIVE, BOARDS
from bise.storage.router import BOARD_STORAGE, REGION_STORAGE, make_store

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
BATCH = 500


def gazette_results(board, pages: tuple[int, int] | None):
    from bise.boards import gazettes
    from bise.http import PoliteSession
    if board.code not in gazettes.PARSERS:
        raise SystemExit(f"{board.code}: gazette parser not written yet")
    gazettes.PAGE_RANGE = pages
    http = PoliteSession(delay=1.0)
    raw_dir = RAW / board.code
    raw_dir.mkdir(parents=True, exist_ok=True)
    local_pdfs = list(dict.fromkeys(sorted(raw_dir.glob("*.pdf")) + sorted(raw_dir.glob("*.PDF"))))
    if not local_pdfs and "gazette" in board.urls:
        urls = board.urls["gazette"]
        for url in [urls] if isinstance(urls, str) else urls:
            try:
                fname = url.rsplit("/", 1)[-1].split("?")[0]
                if not fname.lower().endswith(".pdf"):
                    fname = f"{board.code}_SSC_Annual_2026_Gazette.pdf"
                pdf = http.download(url, raw_dir / fname)
                if pdf not in local_pdfs:
                    local_pdfs.append(pdf)
            except Exception as e:
                print(f"[{board.code}] warning: could not download {url}: {e}")
    if not local_pdfs:
        raise SystemExit(f"[{board.code}] No gazette PDF found in {raw_dir} or online.")

    # Scanned gazettes (e.g. LRK) are OCR'd page by page and can take 45+ min
    # to parse. Cache the result so resuming a run is instant.
    from dataclasses import asdict
    import json
    from bise.models import StudentResult, SubjectMark
    cache = ROOT / "data" / "state" / f"{board.code}_gazette.json"
    if pages is None and cache.exists():
        rows = json.loads(cache.read_text())
        print(f"[{board.code}] loaded {len(rows)} gazette rows from cache", flush=True)
        for d in rows:
            d["subjects"] = [SubjectMark(**s) for s in d.get("subjects") or []]
            yield StudentResult(**d)
        return

    collected = []
    for pdf in local_pdfs:
        print(f"[{board.code}] parsing {pdf.name}", flush=True)
        for row in gazettes.PARSERS[board.code](pdf):
            collected.append(asdict(row))
            yield row
    if pages is None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(collected))
        print(f"[{board.code}] cached {len(collected)} gazette rows -> {cache.name}", flush=True)


class DetailPass:
    """Gazette rows -> per-roll result page (adds subject marks etc.).

    Progress is checkpointed by position in the gazette, and only *after* a
    batch is safely stored (commit), so a crash never loses or skips students."""

    def __init__(self, code, gazette_rows, limit=None, checkpoint=True):
        import json
        from bise.boards import crawlers
        self.crawler = crawlers.DETAIL[code]()
        self.rows, self.limit = gazette_rows, limit
        self.file = ROOT / "data" / "state" / f"{code}_detail.json"
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint = checkpoint      # off for --pages test runs (positions would not match)
        self.done = (json.loads(self.file.read_text())["done"]
                     if checkpoint and self.file.exists() else 0)
        self.start = self.done            # --limit counts from where this run began
        self.pos = 0

    def __iter__(self):
        seen = set()
        if self.done:
            print(f"[{self.crawler.code}] resuming after {self.done} students")
        for r in self.rows:
            if r.roll_no in seen:            # gazettes repeat some rows
                continue
            seen.add(r.roll_no)
            if self.limit and self.pos >= self.start + self.limit:
                return
            self.pos += 1
            if self.pos <= self.done:
                continue
            yield self.crawler.enrich(r)

    def commit(self):
        import json
        self.done = self.pos
        if self.checkpoint:
            self.file.write_text(json.dumps({"done": self.done}))


def lookup_results(board, start: int | None, end: int | None, max_misses: int | None = None):
    """Use --from/--to if given, otherwise every known range for the board."""
    from bise.boards import crawlers
    cls = crawlers.CRAWLERS.get(board.code)
    if cls is None:
        raise SystemExit(f"{board.code}: lookup crawler not written yet")
    ranges = [(start, end)] if start else list(board.ranges)
    if not ranges:
        raise SystemExit(f"{board.code}: no known roll ranges - pass --from/--to")
    crawler = cls()
    if max_misses:
        crawler.max_misses = max_misses
    for lo, hi in ranges:
        yield from crawler.crawl(lo, hi or lo + 99999)


def probe(code, start, end, step):
    """Check every `step`-th roll number (+1) and print which ones exist."""
    from bise.boards import crawlers
    c = crawlers.CRAWLERS[code]()
    for base in range(start, end + 1, step):
        roll = str(base)
        r = c.parse(roll, c.fetch(roll))
        print(f"{roll}: {'FOUND ' + r.name if r else '-'}", flush=True)


def unique(results):
    seen = set()
    for r in results:
        if r.roll_no not in seen:
            seen.add(r.roll_no)
            yield r


def run(codes, args):
    for code in codes:
        board = BOARDS[code]
        if board.method == "unavailable":
            print(f"[{code}] skipped: {board.note}")
            continue
        from bise.boards.crawlers import DETAIL
        store = make_store(board.region, board.code)
        detail = None
        if board.method == "gazette":
            results = gazette_results(board, args.pages)
            if code in DETAIL and not args.no_detail:
                results = detail = DetailPass(code, results, args.limit,
                                               checkpoint=args.pages is None)
        else:
            results = lookup_results(board, args.start, args.end, args.max_misses)
        results = unique(results)                # gazettes repeat some rows
        if args.limit and not detail:           # DetailPass applies the limit itself
            results = itertools.islice(results, args.limit)
        total = 0
        size = 50 if board.method == "lookup" or detail else BATCH   # slow fetches - save often
        try:
            while batch := list(itertools.islice(results, size)):
                for r in batch:
                    max_marks.fill(r)           # subject maximums the board doesn't print
                store.save(batch)
                if detail:
                    detail.commit()
                total += len(batch)
                kind = BOARD_STORAGE.get(board.code, REGION_STORAGE[board.region])
                target_desc = f"{kind} ({store.path.name})" if hasattr(store, "path") else kind
                print(f"[{code}] saved {total} results -> {target_desc}")
        except CaptchaError as exc:
            print(f"[{code}] stopped: CAPTCHA provider unavailable: {exc}")
            print(f"[{code}] {total} results saved this run; re-run later to resume from the checkpoint")
        finally:
            store.close()
        print(f"[{code}] done: {total} results")


def main():
    load_dotenv(ROOT / ".env")
    p = argparse.ArgumentParser(description="BISE 2026 Matric result crawlers")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("boards", nargs="*")
    r.add_argument("--all", action="store_true")
    r.add_argument("--from", dest="start", type=int, help="first roll number (lookup boards)")
    r.add_argument("--to", dest="end", type=int, help="last roll number (lookup boards)")
    r.add_argument("--pages", type=lambda s: tuple(map(int, s.split("-"))))
    r.add_argument("--no-detail", action="store_true",
                   help="gazette boards: store the gazette only, skip the per-roll result pages")
    r.add_argument("--max-misses", type=int,
                   help="lookup boards: give up after this many empty roll numbers in a row (default 200)")
    r.add_argument("--limit", type=int, help="store at most N students per board this run")
    pr = sub.add_parser("probe", help="sample roll numbers to discover a board's valid ranges")
    pr.add_argument("board")
    pr.add_argument("--from", dest="start", type=int, required=True)
    pr.add_argument("--to", dest="end", type=int, required=True)
    pr.add_argument("--step", type=int, default=10000)
    args = p.parse_args()

    if args.cmd == "probe":
        probe(args.board.upper(), args.start, args.end, args.step)
        return
    if args.cmd == "list":
        for b in BOARDS.values():
            extra = f"   ({b.note})" if b.note else ""
            kind = BOARD_STORAGE.get(b.code, REGION_STORAGE[b.region])
            print(f"{b.code:4} {b.name:26} {b.region:12} {b.method:12} -> "
                  f"{kind:6}{extra}")
        return
    codes = [b.code for b in ACTIVE] if args.all else [c.upper() for c in args.boards]
    bad = [c for c in codes if c not in BOARDS]
    if bad or not codes:
        sys.exit(f"unknown/no board codes: {bad} - see `python crawl.py list`")
    run(codes, args)


if __name__ == "__main__":
    main()
