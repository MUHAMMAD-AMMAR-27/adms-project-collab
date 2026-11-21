#!/usr/bin/env python3
"""Step-1 MTN portal verification: solve reCAPTCHA v2 and capture a real result.

Drives the live BISE Multan archive page in a Patchright (stealth Chromium)
session, solves the Google reCAPTCHA v2 widget with PyPasser's offline audio
pipeline, submits one roll number and captures the /archive/fetch JSON.

Acceptance criterion: the captured response contains RESPONSE["SUBJECTS"] with
per-subject obtained marks (PART1_TH / PART1_PR / PART2_TH / PART2_PR / TOTAL).

Usage:
    .venv/bin/python tools/pilot_mtn_portal.py [roll_no]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from patchright.sync_api import sync_playwright
from pypasser.captcha import recaptcha

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BASE_DIR / "data" / "output"

PORTAL = "https://results.bisemultan.edu.pk/archive"
FETCH_MARKER = "/archive/fetch"
SESSION_2026 = "cyNmMzE5dzRzZ2FubnVhbDIwMjY~"  # SSC (10th/Combined) 1st Annual 2026
LEVEL = "tenth"


def main() -> int:
    roll = sys.argv[1] if len(sys.argv) > 1 else "100006"
    out_path = OUT_DIR / "mtn_pilot_result.json"
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    captured: dict = {}
    started = time.time()

    def on_response(resp) -> None:
        if FETCH_MARKER in resp.url:
            try:
                captured["json"] = resp.json()
            except Exception:
                captured["text"] = resp.text()[:2000]
            captured["status"] = resp.status
            captured["url"] = resp.url

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 900},
            locale="en-US",
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            ignore_https_errors=True,
        )
        page = ctx.new_page()
        page.on("response", on_response)

        print(f"[pilot] loading {PORTAL}", flush=True)
        page.goto(PORTAL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)

        print(f"[pilot] selecting level={LEVEL}, session=2026, roll={roll}", flush=True)
        page.locator(f'.level-card[data-level="{LEVEL}"]').click()
        page.locator("#rno").fill(roll)
        page.locator("#session").select_option(SESSION_2026)
        page.wait_for_timeout(500)

        print("[pilot] solving reCAPTCHA v2 (PyPasser offline audio) ...", flush=True)
        try:
            result = recaptcha.v2.solve(page, attempts=1, timeout=15)
            solved = bool(getattr(result, "is_solved", False))
            token = getattr(result, "response_token", "") or ""
            print(f"[pilot] solver: is_solved={solved} token_len={len(token)}", flush=True)
        except Exception as exc:
            solved = False
            token = ""
            print(f"[pilot] solver ERROR: {type(exc).__name__}: {exc}", flush=True)

        if not solved or not token:
            # Still submit: if the checkbox was solved but token extraction
            # disagreed, the page may carry a valid g-recaptcha-response.
            print("[pilot] solver incomplete; attempting submit anyway", flush=True)

        try:
            page.locator("#submitBtn").click(timeout=5000)
        except Exception as exc:
            print(f"[pilot] submit click blocked: {type(exc).__name__}", flush=True)
        try:
            page.wait_for_function(
                "() => document.querySelector('#results') && "
                "document.querySelector('#results').innerText.trim().length > 0",
                timeout=20000,
            )
        except Exception:
            pass
        page.wait_for_timeout(1500)

        page_text = ""
        try:
            page_text = page.locator("#results").inner_text()[:1500]
        except Exception:
            pass

        browser.close()

    report = {
        "roll_no": roll,
        "elapsed_seconds": round(time.time() - started, 2),
        "solver_solved": solved,
        "captured": captured,
        "page_results_text": page_text,
    }

    data = captured.get("json") or {}
    inner = data.get("data") if isinstance(data, dict) else None
    subjects = inner.get("SUBJECTS") if isinstance(inner, dict) else None
    report["server_status_field"] = data.get("status") if isinstance(data, dict) else None
    report["server_message"] = data.get("message") if isinstance(data, dict) else None
    report["subject_count"] = len(subjects) if isinstance(subjects, list) else None
    report["first_subject"] = subjects[0] if isinstance(subjects, list) and subjects else None
    report["has_subject_marks"] = bool(
        isinstance(subjects, list)
        and subjects
        and any(
            k in subjects[0]
            for k in ("PART1_TH", "PART1_PR", "PART2_TH", "PART2_PR", "TOTAL", "MAX_MARKS")
        )
    )

    out_path.write_text(json.dumps(report, indent=2, default=str))
    print("=" * 64, flush=True)
    print(f" roll={roll}  solver_solved={solved}  server_status={report['server_status_field']}")
    print(f" message={report['server_message']}")
    print(f" subjects={report['subject_count']}  has_subject_marks={report['has_subject_marks']}")
    if report["first_subject"]:
        print(f" sample={json.dumps(report['first_subject'], default=str)}")
    print(f" saved -> {out_path}", flush=True)
    print("=" * 64, flush=True)

    return 0 if report["has_subject_marks"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
