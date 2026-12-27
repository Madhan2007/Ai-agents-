"""AgentEngine interface for JARVIS intelligence gateway.

Defines the contract for all agent engines (OpenCode, AGY, fake adapters).
Provides standardized session management, streaming events, and error handling.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional, Dict, Any, List, Tuple
from dataclasses import dataclass, field
from enum import Enum
import json
import time
import logging

logger = logging.getLogger(__name__)


class EngineStatus(Enum):
    """Runtime state of an agent engine."""
    IDLE = "idle"
    BUSY = "busy"
    ERROR = "error"
    COOLDOWN = "cooldown"
    CIRCUIT_BREAKER = "circuit_breaker"


@dataclass
class EngineConfig:
    """Configuration for an agent engine."""
    name: str
    timeout_sec: float = 30.0
    max_retries: int = 2
    cooldown_sec: float = 5.0
    reserve_margin: float = 0.2  # 20% reserve margin
    enabled: bool = True


@dataclass
class AgentRequest:
    """Structured request to an agent engine."""
    id: str = ""
    prompt: str = ""
    context: Dict[str, Any] = field(default_factory=dict)
    task_id: str = ""
    session_id: str = ""
    approved: bool = False
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None
    route: str = "local"
    priority: int = 1


@dataclass
class AgentResponse:
    """Structured response from an agent engine."""
    id: str = ""
    content: str = ""
    intent: str = ""
    route: str = "local"
    status: str = "OK"
    execution_time_ms: float = 0.0
    tokens_used: int = 0
    approved: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None


class EngineResult(Enum):
    OK = "ok"
    FAILED = "failed"
    CANCELLED = "cancelled"
    DENIED = "denied"
    UNSUPPORTED = "unsupported"


class AgentEngine(ABC):
    """Abstract base class for all JARVIS agent engines.

    Subclasses must implement the core event loop and adapter logic.
    Engines are replaceable - OpenCode, AGY, and fake adapters all implement this interface.
    """

    def __init__(self, config: EngineConfig = None):
        if config is None:
            config = EngineConfig(name=self.__class__.__name__)
        self.config = config
        self.status = EngineStatus.IDLE
        self.session_id: str = ""
        self.request_count = 0
        self.error_count = 0
        self.circuit_breaker_count = 0
        self._circuit_breaker_threshold = 3
        self._circuit_breaker_timeout = 60.0
        self._last_failure_time: Optional[float] = None

    # --- Lifecycle ---

    @abstractmethod
    async def initialize(self) -> None:
        """Initialize the engine. Called once at startup."""
        pass

    @abstractmethod
    async def terminate(self) -> None:
        """Clean shutdown of the engine."""
        pass

    @abstractmethod
    async def submit(self, request: AgentRequest) -> AgentResponse:
        """Submit a request and return a response."""
        pass

    @abstractmethod
    def cancel(self, request_id: str) -> bool:
        """Cancel a pending request. Returns True if cancellation succeeded."""
        pass

    @abstractmethod
    def get_status(self) -> Dict[str, Any]:
        """Return engine status dictionary."""
        pass

    # --- Helper methods ---

    def can_accept(self) -> bool:
        """Check if engine can accept new requests."""
        if self.status == EngineStatus.IDLE:
            return True
        if self.status == EngineStatus.COOLDOWN:
            if self._last_failure_time:
                elapsed = time.time() - self._last_failure_time
                return elapsed >= self.config.cooldown_sec
            return True
        if self.status == EngineStatus.CIRCUIT_BREAKER:
            if self._last_failure_time:
                elapsed = time.time() - self._last_failure_time
                return elapsed >= self._circuit_breaker_timeout
            return False
        return False

    def _set_circuit_breaker(self, failed: bool) -> None:
        """Engage or disengage circuit breaker based on failure count."""
        if failed and self.error_count >= self._circuit_breaker_threshold:
            self.status = EngineStatus.CIRCUIT_BREAKER
            self._last_failure_time = time.time()
            logger.warning("Circuit breaker engaged for %s", self.config.name)
        elif not failed and self.status == EngineStatus.CIRCUIT_BREAKER:
            self.status = EngineStatus.IDLE
            logger.info("Circuit breaker disengaged for %s", self.config.name)

    def record_success(self) -> None:
        """Record a successful request."""
        self.error_count = 0
        if self.status != EngineStatus.IDLE:
            self.status = EngineStatus.IDLE
            logger.info("%s engine recovered", self.config.name)

    def record_failure(self) -> None:
        """Record a failed request."""
        self.error_count += 1
        self._set_circuit_breaker(True)


class FakeAgentEngine(AgentEngine):
    """Deterministic fake engine for offline testing and unit tests.

    Simulates engine behavior without external API calls.
    Used for test suites, regression testing, and offline development.
    """

    def __init__(self, config: EngineConfig = None, fixed_response: str = ""):
        super().__init__(config)
        self.fixed_response = fixed_response
        self._responses: Dict[str, AgentResponse] = {}

    async def initialize(self) -> None:
        self.status = EngineStatus.IDLE
        logger.info("Fake engine initialized")

    async def terminate(self) -> None:
        self.status = EngineStatus.IDLE
        logger.info("Fake engine terminated")

    async def submit(self, request: AgentRequest) -> AgentResponse:
        """Submit a request and return a deterministic fake response."""
        if not self.can_accept():
            return AgentResponse(
                status=EngineResult.DENIED.value,
                content="Engine circuit breaker or cooldown active",
                execution_time_ms=0.0,
            )

        self.status = EngineStatus.BUSY
        self.request_count += 1

        # Simulate processing time
        import asyncio
        await asyncio.sleep(0.01)

        # Generate deterministic response based on request prompt
        prompt = request.prompt.lower()

        if "time" in prompt or "clock" in prompt:
            content = "Current time: local deterministic"
        elif "status" in prompt:
            content = "JARVIS status: operational (local mode)"
        elif "note" in prompt or "remember" in prompt:
            content = "Note recorded locally in SQLite"
        elif "open" in prompt:
            content = "Opening registered application (verified)"
        elif "cancel" in prompt or "stop" in prompt:
            content = "Operation cancelled"
        else:
            content = self.fixed_response if self.fixed_response else "I understand"

        response = AgentResponse(
            id=request.id,
            content=content,
            intent="DETERMINISTIC",
            route="local",
            status=EngineResult.OK.value,
            execution_time_ms=15.0,
            tokens_used=28,
            approved=request.approved,
            metadata={"engine": self.config.name, "mode": "fake"},
        )

        self.status = EngineStatus.IDLE
        return response

    def cancel(self, request_id: str) -> bool:
        """Fake cancellation always succeeds."""
        logger.info("Fake engine cancellation: %s", request_id)
        return True

    def get_status(self) -> Dict[str, Any]:
        return {
            "name": self.config.name,
            "status": self.status.value,
            "request_count": self.request_count,
            "error_count": self.error_count,
            "circuit_breaker_count": self.circuit_breaker_count,
        }


class EngineSessionManager:
    """Manages agent engine sessions and routing."""

    def __init__(self):
        self.engines: Dict[str, AgentEngine] = {}
        self.default_engine: Optional[str] = None
        self.session_history: Dict[str, List[Dict]] = {}

    def register(self, name: str, engine: AgentEngine) -> None:
        """Register an agent engine."""
        self.engines[name] = engine
        logger.info("Engine registered: %s", name)

    def set_default(self, name: str) -> None:
        """Set the default engine for request routing."""
        self.default_engine = name
        logger.info("Default engine set: %s", name)

    def submit(self, engine_name: str, request: AgentRequest) -> AgentResponse:
        """Submit a request to a specific engine."""
        if engine_name not in self.engines:
            logger.error("Engine not registered: %s", engine_name)
            return AgentResponse(
                status=EngineResult.FAILED.value,
                content=f"Engine not registered: {engine_name}",
            )

        engine = self.engines[engine_name]
        return asyncio.run(engine.submit(request))

    def get_engine_status(self, engine_name: str) -> Optional[Dict[str, Any]]:
        """Get status of a specific engine."""
        if engine_name in self.engines:
            return self.engines[engine_name].get_status()
        return None


import asyncio

# Global session manager instance
session_manager = EngineSessionManager()
