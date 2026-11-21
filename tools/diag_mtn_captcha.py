#!/usr/bin/env python3
"""Diagnostic: find out exactly why PyPasser's reCAPTCHA audio solve fails."""
from __future__ import annotations

from patchright.sync_api import sync_playwright
from pypasser.captcha.recaptcha.v2 import V2Solver, audio
from pypasser.browsers import get_adapter
from pypasser.exceptions import IpBlock
import requests

PORTAL = "https://results.bisemultan.edu.pk/archive"
SESSION = "cyNmMzE5dzRzZ2FubnVhbDIwMjY~"

info: dict = {}


def probe_audio_step(link: str, dest_dir: str) -> str:
    info["audio_link_head"] = link[:400]
    try:
        r = requests.get(link, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        info["audio_http"] = r.status_code
        info["audio_ctype"] = r.headers.get("content-type", "")
        info["audio_len"] = len(r.content)
        info["audio_head"] = r.content[:200].decode("utf-8", "replace")[:200]
    except Exception as exc:
        info["audio_get_error"] = f"{type(exc).__name__}: {exc}"
        raise
    mp3 = audio.download_audio(link, dest_dir)
    wav = audio.convert_to_wav(mp3)
    return audio.speech_to_text(wav)


with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    ctx = browser.new_context(ignore_https_errors=True)
    page = ctx.new_page()
    page.goto(PORTAL, wait_until="domcontentloaded")
    page.locator('.level-card[data-level="tenth"]').click()
    page.locator("#rno").fill("100006")
    page.locator("#session").select_option(SESSION)
    page.wait_for_timeout(800)

    try:
        adapter = get_adapter("patchright", page)
        solver = V2Solver(attempts=1, timeout=12, audio_step=probe_audio_step)
        result = solver.solve(adapter)
        info["solved"] = bool(getattr(result, "is_solved", False))
    except IpBlock as exc:
        info["ipblock"] = str(exc)
    except Exception as exc:
        info["solve_error"] = f"{type(exc).__name__}: {exc}"

    # Dump any google challenge iframe body we can see
    frames = []
    for fr in page.frames:
        if "google.com/recaptcha" in fr.url:
            try:
                txt = fr.locator("body").inner_text(timeout=3000)
            except Exception as exc:
                txt = f"<error {exc}>"
            frames.append({"url": fr.url[:180], "text": txt[:800]})
    info["google_frames"] = frames

    browser.close()

for k, v in info.items():
    print(f"{k}: {v}")
