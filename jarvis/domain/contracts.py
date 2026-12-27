"""Domain contracts and policy interfaces.

These define the typed ports that adapters must conform to.
Core depends on contracts, not CLI/provider implementations.
"""

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional, Dict, Any, List, Literal
from datetime import datetime, timezone
import uuid


# --- Enum: TaskStatus ---
class TaskStatus(Enum):
    RECEIVED = "RECEIVED"
    ROUTED = "ROUTED"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    RUNNING = "RUNNING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


# --- Enum: Route ---
class Route(Enum):
    LOCAL = "local"
    OPENCODE = "opencode"
    AGY = "agy"
    GROQ = "groq"
    OPENROUTER = "openrouter"
    GEMINI = "gemini"


# --- Enum: PolicyTier ---
class PolicyTier(Enum):
    R0 = "R0"  # Known read-only, in-scope tools
    R1 = "R1"  # Explicit reversible actions if scoped and verified
    R2 = "R2"  # Requires one-time reviewed grant and isolation proof
    R3 = "R3"  # Denied in P0 (arbitrary shell, deletion, etc.)
    UNKNOWN = "UNKNOWN"


# --- Value object: TaskID ---
@dataclass(frozen=True)
class TaskID:
    value: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __str__(self) -> str:
        return self.value


# --- Value object: Timestamp (UTC) ---
@dataclass(frozen=True)
class ISO8601:
    value: str

    @classmethod
    def now(cls) -> "ISO8601":
        return cls(datetime.now(timezone.utc).isoformat())

    def __str__(self) -> str:
        return self.value


# --- Entity: Task ---
@dataclass
class Task:
    id: TaskID
    session_id: str
    request_ref: str
    source: Literal["typed", "voice", "scheduled"]
    status: TaskStatus
    route: Route
    priority: int = 1
    deadline: Optional[ISO8601] = None
    outcome: Optional[str] = None
    created_at: ISO8601 = field(default_factory=ISO8601.now)
    updated_at: ISO8601 = field(default_factory=ISO8601.now)
    version: int = 1

    def advance_status(self, new_status: TaskStatus) -> "Task":
        """Increment version and update status."""
        self.status = new_status
        self.version += 1
        self.updated_at = ISO8601.now()
        return self

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "session_id": self.session_id,
            "request_ref": self.request_ref,
            "source": self.source,
            "status": self.status.value,
            "route": self.route.value,
            "priority": self.priority,
            "deadline": str(self.deadline) if self.deadline else None,
            "outcome": self.outcome,
            "created_at": str(self.created_at),
            "updated_at": str(self.updated_at),
            "version": self.version,
        }


# --- Entity: Memory ---
@dataclass
class Memory:
    id: TaskID = field(default_factory=lambda: TaskID())
    kind: Literal["note", "preference", "instruction", "context"] = "note"
    content: str = ""
    provenance: str = "user"  # user, system, external
    trust: Literal["high", "medium", "low"] = "high"
    sensitivity: Literal["public", "internal", "sensitive"] = "public"
    created_at: ISO8601 = field(default_factory=ISO8601.now)
    updated_at: ISO8601 = field(default_factory=ISO8601.now)
    expires_at: Optional[ISO8601] = None

    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        from datetime import datetime as _dt, timezone as _tz
        return _dt.now(_tz.utc) > _dt.fromisoformat(str(self.expires_at))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "kind": self.kind,
            "content": self.content,
            "provenance": self.provenance,
            "trust": self.trust,
            "sensitivity": self.sensitivity,
            "created_at": str(self.created_at),
            "updated_at": str(self.updated_at),
            "expires_at": str(self.expires_at) if self.expires_at else None,
        }


# --- Entity: Preference ---
@dataclass
class Preference:
    key: str
    value: str
    confirmation_at: ISO8601 = field(default_factory=ISO8601.now)

    def to_dict(self) -> Dict[str, Any]:
        return {"key": self.key, "value": self.value, "confirmation_at": str(self.confirmation_at)}


# --- Data class: QuotaReservation ---
@dataclass
class QuotaReservation:
    group: str
    estimated: float
    ceiling: float
    reserved: float = 0.0

    def reserve(self, amount: float) -> tuple[bool, str]:
        """Attempt to reserve quota. Returns (ok, message).
        
        Rejects negative, NaN, or infinite amount values.
        """
        import math
        if not math.isfinite(amount):
            return False, f"Invalid quota value: {amount} (must be finite)"
        if amount < 0:
            return False, f"Negative quota not allowed: {amount}"
        if self.reserved + amount > self.ceiling:
            return False, f"Ceiling exceeded: {self.reserved + amount:.2f} > {self.ceiling:.2f}"
        self.reserved += amount
        return True, "OK"

    def release(self, amount: float) -> None:
        self.reserved = max(0.0, self.reserved - amount)

    def __repr__(self) -> str:
        return f"QuotaReservation(group={self.group}, estimated={self.estimated}, "                f"ceiling={self.ceiling}, reserved={self.reserved})"


# --- Data class: ApprovalGrant ---
@dataclass
class ApprovalGrant:
    """One-time approval grant bound to exact task/effect/tool/args."""
    task_id: TaskID
    grant_id: TaskID = field(default_factory=lambda: TaskID())
    effect_id: str = ""
    args_hash: str = ""
    scope: str = ""
    expiry: ISO8601 = field(default_factory=ISO8601.now)
    decision: Literal["approve", "deny"] = "approve"
    consumed_at: Optional[ISO8601] = None
    created_at: ISO8601 = field(default_factory=ISO8601.now)

    def is_expired(self) -> bool:
        from datetime import datetime as _dt, timezone as _tz
        now = _dt.now(_tz.utc)
        exp = _dt.fromisoformat(str(self.expiry))
        return now > exp

    def is_consumed(self) -> bool:
        return self.consumed_at is not None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "grant_id": str(self.grant_id),
            "task_id": str(self.task_id),
            "effect_id": self.effect_id,
            "args_hash": self.args_hash,
            "scope": self.scope,
            "expiry": str(self.expiry),
            "decision": self.decision,
            "consumed_at": str(self.consumed_at) if self.consumed_at else None,
            "created_at": str(self.created_at),
        }
