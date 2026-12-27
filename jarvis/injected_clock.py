"""Injected clock for deterministic testing.

Provides timezone-aware timestamps that can be fixed in tests
instead of using datetime.now() directly.
"""

from datetime import datetime, timezone


class InjectedClock:
    """Provides fixable timestamps for test determinism."""

    def __init__(self, fixed_now: str = None):
        if fixed_now is not None:
            self._fixed = fixed_now
        else:
            self._fixed = datetime.now(timezone.utc).isoformat()

    @property
    def now(self) -> str:
        return self._fixed

    @now.setter
    def now(self, value: str) -> None:
        self._fixed = value

    def utcnow(self) -> str:
        return self._fixed

    def __call__(self) -> str:
        return self._fixed


# Convenience: production clock uses real time
production_clock = InjectedClock()
