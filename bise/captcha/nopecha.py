"""Browserless NopeCHA Token API provider for reCAPTCHA v2.

POST sitekey + page URL, receive a job id, poll for the solved token.
Free tier: 100 solves/day with a free API key (set ``NOPECHA_API_KEY``).
"""
from __future__ import annotations

import os
import time

import requests

from .base import (
    CaptchaChallenge,
    CaptchaConfigError,
    CaptchaError,
    CaptchaSolver,
    CaptchaTimeout,
)

API = "https://api.nopecha.com/token"


class NopeCHASolver(CaptchaSolver):
    name = "nopecha"

    def __init__(self, api_key: str | None = None, poll_timeout: float = 90,
                 poll_interval: float = 1.0):
        self.api_key = api_key or os.environ.get("NOPECHA_API_KEY", "").strip()
        self.poll_timeout = poll_timeout
        self.poll_interval = poll_interval
        self.session = requests.Session()

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def solve(self, challenge: CaptchaChallenge) -> str:
        if not self.api_key:
            raise CaptchaConfigError(
                "NopeCHA needs an API key. Set NOPECHA_API_KEY in .env "
                "(free key: https://nopecha.com - 100 solves/day)."
            )
        try:
            r = self.session.post(
                API,
                json={
                    "type": "recaptcha2",
                    "sitekey": challenge.sitekey,
                    "url": challenge.url,
                    "key": self.api_key,
                },
                timeout=30,
            )
            payload = r.json()
        except Exception as exc:
            raise CaptchaError(f"NopeCHA submit: {type(exc).__name__}: {exc}") from exc

        if payload.get("error"):
            raise CaptchaError(f"NopeCHA submit error: {payload['error']}")
        job_id = payload.get("data")
        if not job_id:
            raise CaptchaError(f"NopeCHA unexpected submit response: {payload}")

        deadline = time.monotonic() + self.poll_timeout
        while True:
            try:
                result = self.session.get(
                    API, params={"key": self.api_key, "id": job_id}, timeout=30
                ).json()
            except Exception as exc:
                raise CaptchaError(f"NopeCHA poll: {type(exc).__name__}: {exc}") from exc

            if result.get("error"):
                raise CaptchaError(f"NopeCHA poll error: {result['error']}")
            if result.get("data"):
                return str(result["data"])
            if time.monotonic() >= deadline:
                raise CaptchaTimeout(
                    f"NopeCHA job {job_id} not solved after {self.poll_timeout:.0f}s"
                )
            time.sleep(self.poll_interval)

    def close(self) -> None:
        self.session.close()
