"""Free/offline reCAPTCHA v2 solver backed by PyPasser + Patchright.

PyPasser solves the audio challenge locally (Vosk speech recognition), so it
costs nothing. Google rate-limits the audio endpoint per IP: once a challenge
returns its "automated queries" block page we raise :class:`CaptchaBlocked`.
The caller wraps ``solve`` in :func:`solve_timeout` because PyPasser's internal
element waits have no upper bound.
"""
from __future__ import annotations

from .base import CaptchaBlocked, CaptchaChallenge, CaptchaError, CaptchaSolver


class PyPasserSolver(CaptchaSolver):
    name = "pypasser"

    def __init__(self, headless: bool = True, timeout: float = 12):
        self.headless = headless
        self.timeout = timeout
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None

    def _ensure_page(self, challenge: CaptchaChallenge):
        """Reuse the browser, but reload the page for every challenge.

        A solved reCAPTCHA widget stays checked in the DOM; going back to the
        same page makes the next solve look for an audio button that no longer
        exists. A fresh navigation per roll avoids that stale state.
        """
        if self._page is None:
            from patchright.sync_api import sync_playwright

            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(
                headless=self.headless,
                args=["--disable-blink-features=AutomationControlled"],
            )
            self._context = self._browser.new_context(
                viewport={"width": 1280, "height": 900},
                locale="en-US",
                user_agent=(
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                ignore_https_errors=True,
            )
            self._context.set_default_timeout(15_000)
            self._context.set_default_navigation_timeout(30_000)
            self._page = self._context.new_page()
        self._page.goto(challenge.url, wait_until="domcontentloaded", timeout=30000)
        self._page.wait_for_timeout(500)
        if challenge.prepare is not None:
            challenge.prepare(self._page)
        return self._page

    def solve(self, challenge: CaptchaChallenge) -> str:
        from pypasser.captcha import recaptcha
        from pypasser.exceptions import IpBlock

        page = challenge.page or self._ensure_page(challenge)
        try:
            # One transcription attempt per page: repeated audio downloads from
            # the same IP are what trigger Google's abuse page.
            result = recaptcha.v2.solve(page, attempts=1, timeout=self.timeout)
        except IpBlock as exc:
            raise CaptchaBlocked(f"PyPasser: Google blocked this IP: {exc}") from exc
        except Exception as exc:
            message = str(exc).lower()
            if "automated queries" in message or "too many tries" in message:
                raise CaptchaBlocked(f"PyPasser: {exc}") from exc
            raise CaptchaError(f"PyPasser: {type(exc).__name__}: {exc}") from exc

        token = getattr(result, "response_token", None)
        if not getattr(result, "is_solved", False) or not token:
            raise CaptchaError("PyPasser: challenge not solved (no token)")
        return token

    def close(self) -> None:
        if self._browser is not None:
            try:
                self._browser.close()
            finally:
                self._browser = None
        if self._pw is not None:
            try:
                self._pw.stop()
            finally:
                self._pw = None
        self._page = self._context = None
