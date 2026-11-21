"""CAPTCHA solving providers.

All solvers implement the same tiny interface: give them a
:class:`CaptchaChallenge` (sitekey + page URL, plus an optional browser-page
preparation callback) and get back a ready ``g-recaptcha-response`` token.

Provider:
  * ``PyPasserSolver`` - free, offline audio challenge via Patchright. Works
    until Google flags the machine's IP.

Use :func:`build_solver` to get the configured solver chain.
"""
from .base import (
    CaptchaChallenge,
    CaptchaConfigError,
    CaptchaError,
    CaptchaSolver,
    CaptchaTimeout,
    solve_timeout,
)
from .chain import ChainSolver, build_solver
from .pypasser import PyPasserSolver

__all__ = [
    "CaptchaChallenge",
    "CaptchaConfigError",
    "CaptchaError",
    "CaptchaSolver",
    "CaptchaTimeout",
    "ChainSolver",
    "PyPasserSolver",
    "build_solver",
    "solve_timeout",
]
