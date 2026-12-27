"""Request and result enums for JARVIS core.

Defines the structured enums for requests, results, and intent matching.
No external API calls. All values are deterministic local types.
"""

from enum import Enum, auto
from typing import Optional, Literal, Dict, Any
from dataclasses import dataclass, field
from .contracts import TaskStatus, Route, PolicyTier, TaskID, ISO8601


# --- Enum: RequestIntent ---
# Anchored command templates and registered aliases for deterministic matching
class RequestIntent(Enum):
    NONE = auto()           # No recognized intent
    TIME = auto()           # "what time is it" type commands
    OPEN_APP = auto()       # "open <app>" type commands
    CREATE_NOTE = auto()    # "remember this" type commands
    DELETE = auto()         # Delete/cancel operations
    STATUS = auto()         # Status/query operations
    UNKNOWN = auto()        # Ambiguous/sensitive - needs clarification
    UNSUPPORTED = auto()    # Command not in registered scope


# --- Enum: CommandResult ---
# Result of local command dispatch (no external inference)
class CommandResult(Enum):
    OK = auto()             # Command executed successfully
    AMBIGUOUS = auto()      # Multiple possible interpretations
    DENIED = auto()         # Policy/tier denied the action
    UNSUPPORTED = auto()    # Command not in registered scope
    FAILED = auto()         # Execution error
    CANCELLED = auto()      # User or system cancellation


# --- Data class: Request ---
@dataclass
class Request:
    """Structured request entering the system."""
    id: TaskID = field(default_factory=lambda: TaskID())
    source: Literal["typed", "voice", "scheduled"] = "typed"
    raw_text: str = ""
    normalized: str = ""  # normalized/lowered, trimmed text
    intent: RequestIntent = RequestIntent.NONE
    args: Dict[str, Any] = field(default_factory=dict)
    route_preference: Optional[Route] = None
    created_at: ISO8601 = field(default_factory=ISO8601.now)

    def matches(self, intent: RequestIntent) -> bool:
        return self.intent == intent

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "source": self.source,
            "raw_text": self.raw_text,
            "normalized": self.normalized,
            "intent": self.intent.name,
            "args": self.args,
            "route_preference": self.route_preference.value if self.route_preference else None,
            "created_at": str(self.created_at),
        }


# --- Data class: Result ---
@dataclass
class Result:
    """Structured result returning from command dispatch or agent work."""
    request_id: TaskID
    status: CommandResult
    output: str = ""  # Human-readable output or error description
    task_id: Optional[TaskID] = None  # Associated task ID if created
    route: Route = Route.LOCAL
    execution_time_ms: Optional[float] = None
    approved: bool = False  # Whether an explicit approval was granted
    created_at: ISO8601 = field(default_factory=ISO8601.now)

    def is_success(self) -> bool:
        return self.status == CommandResult.OK

    def is_terminal(self) -> bool:
        return self.status in (
            CommandResult.OK,
            CommandResult.DENIED,
            CommandResult.FAILED,
            CommandResult.CANCELLED,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "request_id": str(self.request_id),
            "status": self.status.name,
            "output": self.output,
            "task_id": str(self.task_id) if self.task_id else None,
            "route": self.route.value,
            "execution_time_ms": self.execution_time_ms,
            "approved": self.approved,
            "created_at": str(self.created_at),
        }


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


# --- Injected Clock (for testing) ---
class InjectedClock:
    """Provides timezone-aware timestamps that can be injected in tests.

    Used instead of datetime.now() to enable deterministic test clocks.
    In production, uses ISO8601.now() which calls datetime.now(timezone.utc).
    """

    def __init__(self, fixed_now: Optional[str] = None):
        if fixed_now is not None:
            self._fixed_now = fixed_now
        else:
            from datetime import datetime as _dt, timezone as _tz
            self._fixed_now = _dt.now(_tz.utc).isoformat()

    @property
    def now(self) -> str:
        return self._fixed_now

    @now.setter
    def now(self, value: str) -> None:
        self._fixed_now = value

    def utcnow(self) -> str:
        return self._fixed_now

    def __call__(self) -> str:
        return self._fixed_now


# Mock clock for production use (equivalent to ISO8601.now())
production_clock = InjectedClock()  # Will use real time via ISO8601.now()
