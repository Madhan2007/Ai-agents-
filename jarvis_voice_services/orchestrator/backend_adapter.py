"""Adapters connecting the voice pipeline to JARVIS Core through documented ports.

Does NOT modify any core backend module owned by OpenCode.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from ..contracts import CoreRequest, CoreResponse

logger = logging.getLogger(__name__)


class FakeCoreBackend:
    """Deterministic fake JARVIS Core backend exclusively for automated tests."""

    def __init__(
        self,
        *,
        responder: Optional[Callable[[CoreRequest], CoreResponse]] = None,
        should_fail: bool = False,
        delay_sec: float = 0.0,
    ) -> None:
        self.responder = responder
        self.should_fail = should_fail
        self.delay_sec = delay_sec
        self.received_requests: List[CoreRequest] = []

    async def process_request(self, request: CoreRequest) -> CoreResponse:
        self.received_requests.append(request)
        if self.delay_sec > 0:
            import asyncio
            await asyncio.sleep(self.delay_sec)
        if self.should_fail:
            return CoreResponse(
                success=False,
                task_id=request.task_id,
                response_text="Backend error occurred.",
                route="local",
                intent="NONE",
                status="FAILED",
                error_message="Simulated backend failure.",
            )
        if self.responder is not None:
            return self.responder(request)

        lower = request.text.lower().strip()
        if "time" in lower:
            return CoreResponse(
                success=True,
                task_id=request.task_id,
                response_text="The time is 10:30 AM (fake backend).",
                route="local",
                intent="TIME",
                status="OK",
                execution_time_ms=1.2,
            )
        if "status" in lower:
            return CoreResponse(
                success=True,
                task_id=request.task_id,
                response_text="JARVIS is operational in local test mode.",
                route="local",
                intent="STATUS",
                status="OK",
                execution_time_ms=0.9,
            )
        return CoreResponse(
            success=False,
            task_id=request.task_id,
            response_text="Command not recognized in fake backend.",
            route="local",
            intent="UNSUPPORTED",
            status="UNSUPPORTED",
        )

    def get_status(self) -> Dict[str, Any]:
        return {"backend": "fake", "connected": True, "requests": len(self.received_requests)}


class JarvisCoreBackendAdapter:
    """Connects cleanly to the existing JARVIS backend without modifying its code.

    Tries ``jarvis.application.orchestrator.JARVISOrchestratorG4`` first, and
    gracefully falls back to deterministic local command matching from
    ``jarvis.cli`` when the upstream orchestrator constructor has a pending
    fix on this branch (keeps our branch completely decoupled from OpenCode's
    uncommitted changes).
    """

    def __init__(self) -> None:
        self._orchestrator: Any = None
        self._cli_helpers: Optional[tuple] = None
        self._mode = "uninitialized"
        self._init_error: Optional[str] = None
        self._init_backend()

    def _init_backend(self) -> None:
        try:
            from jarvis.application.orchestrator import JARVISOrchestratorG4  # type: ignore[import-not-found]
            self._orchestrator = JARVISOrchestratorG4()
            self._mode = "orchestrator_g4"
            return
        except Exception as exc:
            self._init_error = f"JARVISOrchestratorG4 unavailable: {exc}"
            logger.info("JARVISOrchestratorG4 unavailable (%s); falling back to jarvis.cli helpers.", exc)

        try:
            from jarvis.cli import determine_route_anchored, extract_args, match_intent_anchored, REQUIRED_ARGS  # type: ignore[import-not-found]
            self._cli_helpers = (match_intent_anchored, extract_args, determine_route_anchored, REQUIRED_ARGS)
            self._mode = "cli_deterministic"
        except Exception as exc:
            self._init_error = (
                f"{self._init_error}; jarvis.cli unavailable: {exc}"
                if self._init_error
                else f"jarvis.cli unavailable: {exc}"
            )
            logger.warning("JARVIS CLI helpers unavailable: %s", exc)
            self._mode = "unavailable"

    async def process_request(self, request: CoreRequest) -> CoreResponse:
        start = time.monotonic()

        if self._mode == "orchestrator_g4" and self._orchestrator is not None:
            try:
                outcome = await self._orchestrator.process_request_g4(request.text)
                elapsed_ms = float(outcome.get("execution_time_ms", (time.monotonic() - start) * 1000.0))
                output_text = str(outcome.get("output", ""))
                succeeded = bool(outcome.get("success", False))
                explicit_error = outcome.get("error") or outcome.get("error_message")
                is_system_error = not succeeded and (
                    bool(explicit_error) or output_text.startswith("System error:")
                )
                if succeeded:
                    status = "OK"
                    error_msg = None
                elif is_system_error:
                    status = "FAILED"
                    error_msg = str(explicit_error or output_text)
                else:
                    status = str(outcome.get("status") or "UNSUPPORTED")
                    error_msg = None
                return CoreResponse(
                    success=succeeded,
                    task_id=request.task_id,
                    response_text=output_text,
                    route=str(outcome.get("route", "local")),
                    intent=str(outcome.get("intent", "NONE")),
                    status=status,
                    execution_time_ms=round(elapsed_ms, 2),
                    requires_approval=bool(outcome.get("requires_approval", False)),
                    error_message=error_msg,
                )
            except Exception as exc:
                logger.warning("Orchestrator call failed: %s", exc)
                return CoreResponse(
                    success=False,
                    task_id=request.task_id,
                    response_text="Backend execution error.",
                    route="local",
                    status="FAILED",
                    execution_time_ms=round((time.monotonic() - start) * 1000.0, 2),
                    error_message=str(exc),
                )

        if self._mode == "cli_deterministic" and self._cli_helpers is not None:
            match_fn, extract_fn, route_fn, required_map = self._cli_helpers
            intent, raw_args = match_fn(request.text)
            args = extract_fn(intent, raw_args, required_map.get(intent, []))
            route = route_fn(intent, args)
            intent_name = getattr(intent, "name", str(intent))
            route_val = getattr(route, "value", str(route))
            elapsed_ms = round((time.monotonic() - start) * 1000.0, 2)

            if intent_name == "TIME":
                now_str = datetime.now().strftime("%I:%M %p")
                return CoreResponse(
                    success=True,
                    task_id=request.task_id,
                    response_text=f"The current local time is {now_str}.",
                    route=route_val,
                    intent=intent_name,
                    status="OK",
                    execution_time_ms=elapsed_ms,
                )
            if intent_name == "STATUS":
                return CoreResponse(
                    success=True,
                    task_id=request.task_id,
                    response_text="JARVIS local voice pipeline is operational.",
                    route=route_val,
                    intent=intent_name,
                    status="OK",
                    execution_time_ms=elapsed_ms,
                )
            if intent_name == "DELETE":
                return CoreResponse(
                    success=False,
                    task_id=request.task_id,
                    response_text="Deletion is blocked by policy tier R3 in P0 mode.",
                    route=route_val,
                    intent=intent_name,
                    status="DENIED",
                    execution_time_ms=elapsed_ms,
                )
            return CoreResponse(
                success=False,
                task_id=request.task_id,
                response_text=(
                    "Request matched no direct local voice action; forward to JARVIS Core "
                    "or use typed input for full agent/approval workflow."
                ),
                route=route_val,
                intent=intent_name,
                status="UNSUPPORTED",
                execution_time_ms=elapsed_ms,
            )

        return CoreResponse(
            success=False,
            task_id=request.task_id,
            response_text="JARVIS backend is not connected.",
            route="local",
            status="UNAVAILABLE",
            error_message="Neither orchestrator nor CLI deterministic helpers could be imported.",
        )

    def get_status(self) -> Dict[str, Any]:
        return {
            "backend": "jarvis_core",
            "mode": self._mode,
            "connected": self._mode != "unavailable",
            "init_error": self._init_error,
        }
