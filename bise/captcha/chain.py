"""Provider chain with automatic fallback and sticky disabling.

A provider that gets IP-blocked is disabled for the rest of the process, so a
119k-roll run never wastes minutes retrying a solver that cannot work.
"""
from __future__ import annotations

from .base import CaptchaBlocked, CaptchaChallenge, CaptchaError, CaptchaSolver
from .pypasser import PyPasserSolver


class ChainSolver(CaptchaSolver):
    name = "chain"

    def __init__(self, solvers: list[CaptchaSolver]):
        self.solvers = solvers
        self.disabled: set[str] = set()
        self.attempts: dict[str, int] = {s.name: 0 for s in solvers}
        self.successes: dict[str, int] = {s.name: 0 for s in solvers}

    def solve(self, challenge: CaptchaChallenge) -> str:
        errors: list[str] = []
        for solver in self.solvers:
            if solver.name in self.disabled:
                continue
            self.attempts[solver.name] += 1
            try:
                token = solver.solve(challenge)
            except CaptchaError as exc:
                errors.append(f"{solver.name}: {exc}")
                if isinstance(exc, CaptchaBlocked):
                    print(f"[captcha] disabling {solver.name}: {exc}", flush=True)
                    self.disabled.add(solver.name)
                    solver.close()
                continue
            self.successes[solver.name] += 1
            return token
        raise CaptchaError("all solvers failed -> " + " | ".join(errors))

    def report(self) -> dict:
        return {
            "attempts": dict(self.attempts),
            "successes": dict(self.successes),
            "disabled": sorted(self.disabled),
        }

    def close(self) -> None:
        for solver in self.solvers:
            solver.close()


def build_solver(order: str | None = None) -> ChainSolver:
    """Build the local solver chain (no paid API keys required)."""
    order = order or "pypasser"
    factories = {
        "pypasser": lambda: PyPasserSolver(),
    }
    solvers = []
    for name in (n.strip().lower() for n in order.split(",") if n.strip()):
        if name not in factories:
            raise CaptchaError(f"unknown solver {name!r} (available: pypasser)")
        solvers.append(factories[name]())
    if not solvers:
        raise CaptchaError("no CAPTCHA solvers configured")
    return ChainSolver(solvers)
