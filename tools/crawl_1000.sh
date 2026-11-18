#!/usr/bin/env bash
# Crawl 1000 students from every active board, each into its region's storage.
# Access boards share one .accdb file, so they run one after another;
# the rest use separate files / MySQL and run in parallel.
cd "$(dirname "$0")/.."
mkdir -p data/logs
export PYTHONUNBUFFERED=1
run() { .venv/bin/python crawl.py run "$@" --limit 1000; }

run RWP GRW FSD DGK FED > data/logs/access.log 2>&1 &
for b in ATD MKD HYD SKR AJK QTA; do
    run "$b" > "data/logs/$b.log" 2>&1 &
done
wait
echo "ALL DONE"
for f in data/logs/*.log; do echo "== $f"; grep -E "done:|Error|Traceback" "$f"; done
