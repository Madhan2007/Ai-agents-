"""Quota manager for JARVIS auxiliary LLM gateways.

Implements configurable reserve margin, atomic quota reservations,
rate-limit tracking, and usage persistence. Core requirement for P0:
never promise unlimited free inference; agent-internal model turns
can consume quota even when zero JARVIS auxiliary calls occur.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
import json
import math
import os
import threading
import time
import logging

logger = logging.getLogger(__name__)


class QuotaResult(Enum):
    """Result of a quota reservation attempt."""
    OK = "ok"
    EXCEEDED = "exceeded"
    INVALID = "invalid"
    DENIED = "denied"


@dataclass
class QuotaReservation:
    """Represents a quota reservation with ceiling and reserve margin."""
    group: str
    estimated: float  # Estimated cost for this request
    ceiling: float    # Maximum allowed reserved amount
    reserved: float = 0.0  # Currently reserved amount
    reserve_margin: float = 0.2  # 20% reserve margin by default
    _reservation_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    def reserve(self, amount: float) -> Tuple[QuotaResult, str]:
        """Attempt to reserve quota atomically.

        Rejects negative, NaN, or infinite amount values.
        Enforces ceiling with conservative reserve margin.
        """
        if not math.isfinite(amount):
            return QuotaResult.INVALID, f"Invalid quota value: {amount} (must be finite)"
        if amount < 0:
            return QuotaResult.INVALID, f"Negative quota not allowed: {amount}"

        with self._reservation_lock:
            if not math.isfinite(self.ceiling) or self.ceiling <= 0:
                return (
                    QuotaResult.EXCEEDED,
                    f"Quota ceiling invalid or exhausted: {self.ceiling}",
                )
            margin = min(max(self.reserve_margin, 0.0), 1.0)
            effective_ceiling = self.ceiling * (1.0 - margin)
            proposed = self.reserved + amount
            if proposed > effective_ceiling:
                return (
                    QuotaResult.EXCEEDED,
                    f"Ceiling exceeded with reserve margin: {proposed:.4f} > {effective_ceiling:.4f}",
                )
            self.reserved = proposed
            return QuotaResult.OK, "OK"

    def release(self, amount: float) -> None:
        if not math.isfinite(amount) or amount < 0:
            return
        with self._reservation_lock:
            self.reserved = max(0.0, self.reserved - amount)


@dataclass
class QuotaManagerConfig:
    """Configuration for the quota manager."""
    group: str
    ceiling: float
    reserve_margin: float = 0.2  # 20% reserve margin by default
    usage_log_path: Optional[str] = None


@dataclass
class QuotaState:
    """Current quota state for tracking and persistence."""
    group: str
    ceiling: float
    reserved: float = 0.0
    total_consumed: float = 0.0
    reservation_count: int = 0
    release_count: int = 0
    last_reset: float = field(default_factory=time.time)

    @property
    def usage_ratio(self) -> float:
        if self.ceiling <= 0:
            return 0.0
        return self.reserved / self.ceiling

    @property
    def available(self) -> float:
        return max(0.0, self.ceiling - self.reserved)

    @property
    def is_exhausted(self) -> bool:
        return not math.isfinite(self.ceiling) or self.ceiling <= 0 or self.reserved >= self.ceiling

    def release(self, amount: float) -> None:
        """Release a previous reservation."""
        self.reserved = max(0.0, self.reserved - amount)
        self.release_count += 1


@dataclass
class QuotaRecord:
    """A single quota reservation record for logging/persistence."""
    id: str
    group: str
    requested: float
    granted: float
    reserved_after: float
    timestamp: float
    success: bool


class QuotaManager:
    """Manages quota reservations for auxiliary LLM gateways.

    Features:
    - Configurable ceiling with configurable reserve margin (default 20%)
    - Thread-safe atomic reservation/release operations
    - Usage tracking and logging
    - Quota state persistence support
    - Invalid value rejection (negative, NaN, infinite)
    """

    def __init__(self, config: QuotaManagerConfig):
        self.config = config
        self.state = QuotaState(
            group=config.group,
            ceiling=config.ceiling,
        )
        self._history: List[QuotaRecord] = []
        self._log_path = config.usage_log_path
        self._lock = threading.RLock()

        logger.info("QuotaManager initialized: group=%s, ceiling=%.2f", config.group, config.ceiling)

    def _effective_ceiling(self) -> float:
        margin = min(max(self.config.reserve_margin, 0.0), 1.0)
        return self.state.ceiling * (1.0 - margin)

    def reserve(self, amount: float) -> Tuple[QuotaResult, str]:
        """Attempt to reserve quota atomically.

        Rejects negative, NaN, or infinite amount values.
        Enforces ceiling with configured reserve margin.
        """
        if not math.isfinite(amount):
            return QuotaResult.INVALID, f"Invalid quota value: {amount} (must be finite)"
        if amount < 0:
            return QuotaResult.INVALID, f"Negative quota not allowed: {amount}"

        with self._lock:
            if not math.isfinite(self.state.ceiling) or self.state.ceiling <= 0:
                return (
                    QuotaResult.EXCEEDED,
                    f"Quota ceiling invalid or exhausted: {self.state.ceiling}",
                )
            effective_ceiling = self._effective_ceiling()
            proposed = self.state.reserved + amount

            if proposed > effective_ceiling:
                return (
                    QuotaResult.EXCEEDED,
                    f"Ceiling exceeded with reserve margin: {proposed:.4f} > {effective_ceiling:.4f}",
                )

            self.state.reserved = proposed
            self.state.reservation_count += 1

            record = QuotaRecord(
                id=f"qr-{time.time()}",
                group=self.config.group,
                requested=amount,
                granted=amount,
                reserved_after=self.state.reserved,
                timestamp=time.time(),
                success=True,
            )
            self._history.append(record)
            if self._log_path:
                self._persist_record(record)
            return QuotaResult.OK, "OK"

    def record_consumption(self, amount: float) -> None:
        """Record confirmed token/unit consumption."""
        if not math.isfinite(amount) or amount < 0:
            return
        with self._lock:
            self.state.total_consumed += amount

    def release(self, amount: float) -> Tuple[QuotaResult, str]:
        """Release a previous quota reservation atomically."""
        if not math.isfinite(amount) or amount < 0:
            return QuotaResult.INVALID, f"Invalid release amount: {amount}"

        with self._lock:
            self.state.release(amount)

            record = QuotaRecord(
                id=f"qr-release-{time.time()}",
                group=self.config.group,
                requested=amount,
                granted=0.0,
                reserved_after=self.state.reserved,
                timestamp=time.time(),
                success=True,
            )
            self._history.append(record)

            if self._log_path:
                self._persist_record(record)

            logger.debug("Quota released: %s -> total: %.2f", amount, self.state.reserved)
            return QuotaResult.OK, "OK"

    def _persist_record(self, record: QuotaRecord) -> None:
        """Persist a quota record to the log file."""
        try:
            parent = os.path.dirname(self._log_path or "")
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(self._log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record.__dict__) + "\n")
        except Exception as e:
            logger.warning("Failed to persist quota record: %s", e)

    def get_state(self) -> QuotaState:
        """Return current quota state."""
        with self._lock:
            return self.state

    def reset(self, new_ceiling: Optional[float] = None) -> None:
        """Reset quota state (for testing or new session)."""
        with self._lock:
            if new_ceiling is not None:
                self.state.ceiling = new_ceiling
            self.state.reserved = 0.0
            self.state.total_consumed = 0.0
            self.state.reservation_count = 0
            self.state.release_count = 0
            self.state.last_reset = time.time()
            logger.info("Quota state reset for group: %s", self.config.group)

    def get_usage_summary(self) -> Dict[str, Any]:
        """Return a usage summary dictionary."""
        with self._lock:
            return {
                "group": self.config.group,
                "ceiling": self.state.ceiling,
                "effective_ceiling": round(self._effective_ceiling(), 4),
                "reserve_margin": self.config.reserve_margin,
                "reserved": self.state.reserved,
                "available": self.state.available,
                "usage_ratio": round(self.state.usage_ratio, 4),
                "is_exhausted": self.state.is_exhausted,
                "reservation_count": self.state.reservation_count,
                "release_count": self.state.release_count,
                "total_consumed": self.state.total_consumed,
            }


def create_quota_manager(
    group: str,
    ceiling: float,
    reserve_margin: float = 0.2,
    usage_log_path: Optional[str] = None,
) -> QuotaManager:
    """Create a quota manager with the given configuration."""
    config = QuotaManagerConfig(
        group=group,
        ceiling=ceiling,
        reserve_margin=reserve_margin,
        usage_log_path=usage_log_path,
    )
    return QuotaManager(config)
