"""Provider-neutral CAPTCHA challenge and solver interface."""
from __future__ import annotations

import contextlib
import signal
import threading
from dataclasses import dataclass
from typing import Any, Callable


class CaptchaError(RuntimeError):
    """Base class for every solver failure (safe to fall back from)."""


class CaptchaConfigError(CaptchaError):
    """A provider is not configured (e.g. missing API key)."""


class CaptchaBlocked(CaptchaError):
    """The provider's IP/challenge source was blocked - disable and move on."""


class CaptchaTimeout(CaptchaError):
    """A solve job did not finish in time."""


@dataclass
class CaptchaChallenge:
    """What a solver needs to produce a token.

    ``prepare`` is only used by browser-driving solvers: it is called with the
    freshly loaded page so provider code stays board-agnostic (the MTN crawler
    supplies a callback that selects the result type and enters the session).
    """

    sitekey: str
    url: str
    prepare: Callable[[Any], None] | None = None
    page: Any | None = None


class CaptchaSolver:
    name = "base"

    def solve(self, challenge: CaptchaChallenge) -> str:
        raise NotImplementedError

    def close(self) -> None:
        """Release any browser/session held by the provider."""


@contextlib.contextmanager
def solve_timeout(seconds: float, solver_name: str = "solver"):
    """Bound a blocking solve.

    PyPasser's Playwright adapter can wait forever (``timeout=0`` internally),
    so a SIGALRM watchdog is used on Unix. The exception is raised in the main
    thread, letting the caller discard the stuck browser and build a fresh one.
    """
    if (seconds <= 0 or not hasattr(signal, "SIGALRM")
            or threading.current_thread() is not threading.main_thread()):
        yield
        return

    def handler(_signum, _frame):
        raise CaptchaTimeout(f"{solver_name}: no token after {seconds:g}s")

    previous = signal.signal(signal.SIGALRM, handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
