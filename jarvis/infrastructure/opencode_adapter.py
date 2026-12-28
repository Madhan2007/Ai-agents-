"""OpenCode adapter for JARVIS intelligence gateway.

Provides integration with OpenCode CLI as the primary intelligence engine.
Implements the AgentEngine interface for deterministic fake integration
testing and production use when OpenCode is installed and verified.

Security & reliability guarantees:
- Fails closed when CLI is missing, disabled, timed out, or cancelled.
- Tracks active subprocesses so cancel(request_id) really terminates them.
- Never fabricates responses or bypasses native permission controls.
- Marks sandbox_verified=False until explicitly verified (E06 gate).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
import time
from typing import Any, Dict, List, Optional, Set

from .engine_interface import (
    AgentEngine,
    AgentRequest,
    AgentResponse,
    EngineConfig,
    EngineResult,
    EngineStatus,
)

logger = logging.getLogger(__name__)


class OpenCodeAdapter(AgentEngine):
    """Adapter for OpenCode CLI integration (primary agent engine)."""

    def __init__(
        self,
        config: Optional[EngineConfig] = None,
        binary_path: Optional[str] = None,
        sandbox_verified: bool = False,
    ):
        super().__init__(config or EngineConfig(name="opencode"))
        self._opencode_path: Optional[str] = binary_path
        self._session_token: Optional[str] = None
        self.sandbox_verified: bool = sandbox_verified
        self._active_processes: Dict[str, asyncio.subprocess.Process] = {}
        self._cancelled_ids: Set[str] = set()
        if self._opencode_path is None:
            self._initialize_opencode_path()

    def _initialize_opencode_path(self) -> None:
        """Find OpenCode CLI executable path without running it."""
        for candidate in ("opencode", "opencode-cli"):
            found = shutil.which(candidate)
            if found:
                self._opencode_path = found
                logger.info("OpenCode CLI found at: %s", found)
                return

        for extra in ("~/.opencode/bin/opencode", "/opt/homebrew/bin/opencode"):
            expanded = os.path.expanduser(extra)
            if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
                self._opencode_path = expanded
                logger.info("OpenCode CLI found at: %s", expanded)
                return

        logger.warning("OpenCode CLI not found in PATH - OpenCode adapter unavailable")

    async def initialize(self) -> None:
        self.status = EngineStatus.IDLE
        if self._opencode_path:
            logger.info("OpenCode adapter ready (CLI path discovered)")
        else:
            logger.warning("OpenCode adapter: CLI not available")

    async def terminate(self) -> None:
        for req_id in list(self._active_processes.keys()):
            self.cancel(req_id)
        self.status = EngineStatus.IDLE
        self._session_token = None
        logger.info("OpenCode adapter terminated")

    def is_available(self) -> bool:
        return bool(self.config.enabled and self._opencode_path)

    async def submit(self, request: AgentRequest) -> AgentResponse:
        """Submit a request to OpenCode CLI with bounded timeout and cancellation."""
        req_id = request.id or request.task_id or "jarvis-session"
        if not self.config.enabled:
            return AgentResponse(
                id=req_id,
                route="opencode",
                status=EngineResult.DENIED.value,
                content="OpenCode engine is disabled",
                error="opencode_disabled",
            )
        if not self._opencode_path:
            return AgentResponse(
                id=req_id,
                route="opencode",
                status=EngineResult.FAILED.value,
                content="OpenCode CLI not available",
                error="opencode_unavailable",
            )
        if not self.can_accept():
            return AgentResponse(
                id=req_id,
                route="opencode",
                status=EngineResult.DENIED.value,
                content="OpenCode engine circuit breaker or cooldown active",
                error="opencode_circuit_breaker",
            )
        if req_id in self._cancelled_ids:
            self._cancelled_ids.discard(req_id)
            return AgentResponse(
                id=req_id,
                route="opencode",
                status=EngineResult.CANCELLED.value,
                content="OpenCode request cancelled before dispatch",
                error="cancelled",
            )

        self.status = EngineStatus.BUSY
        self.request_count += 1
        start = time.monotonic()
        tmp_path: Optional[str] = None
        process: Optional[asyncio.subprocess.Process] = None

        try:
            cmd: List[str] = [self._opencode_path, "--json", "run"]
            payload = {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "codex.run",
                "params": {
                    "prompt": request.prompt,
                    "context": request.context,
                    "task_id": request.task_id,
                    "session_id": request.session_id,
                    "approved": request.approved,
                    "max_tokens": request.max_tokens,
                    "temperature": request.temperature,
                },
            }

            with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8") as tmp:
                json.dump(payload, tmp)
                tmp_path = tmp.name

            process = await asyncio.create_subprocess_exec(
                *cmd,
                tmp_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            self._active_processes[req_id] = process

            timeout_sec = self.config.timeout_sec if self.config else 30.0
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_sec)
            elapsed_ms = round((time.monotonic() - start) * 1000, 2)

            if req_id in self._cancelled_ids:
                self._cancelled_ids.discard(req_id)
                return AgentResponse(
                    id=req_id,
                    route="opencode",
                    status=EngineResult.CANCELLED.value,
                    content="OpenCode request cancelled",
                    execution_time_ms=elapsed_ms,
                    error="cancelled",
                )

            if process.returncode == 0 and stdout:
                try:
                    response_data = json.loads(stdout.decode("utf-8", errors="replace"))
                    parsed = self._parse_opencode_response(response_data, request)
                    if parsed.status == EngineResult.OK.value:
                        self.record_success()
                    else:
                        self.record_failure()
                    if parsed.execution_time_ms <= 0:
                        parsed.execution_time_ms = elapsed_ms
                    return parsed
                except (json.JSONDecodeError, KeyError, TypeError) as exc:
                    self.record_failure()
                    logger.error("Failed to parse OpenCode response: %s", exc)
                    return AgentResponse(
                        id=req_id,
                        route="opencode",
                        status=EngineResult.FAILED.value,
                        content="Malformed response from OpenCode CLI",
                        execution_time_ms=elapsed_ms,
                        error=f"parse_error:{exc}",
                        metadata={"engine": "opencode"},
                    )

            self.record_failure()
            error_msg = stderr.decode("utf-8", errors="replace")[:200] if stderr else f"rc={process.returncode}"
            logger.error("OpenCode CLI error (rc=%s): %s", process.returncode, error_msg)
            return AgentResponse(
                id=req_id,
                route="opencode",
                status=EngineResult.FAILED.value,
                content="OpenCode request failed",
                execution_time_ms=elapsed_ms,
                error=error_msg,
                metadata={"engine": "opencode", "returncode": process.returncode},
            )

        except asyncio.TimeoutError:
            elapsed_ms = round((time.monotonic() - start) * 1000, 2)
            if process is not None and process.returncode is None:
                try:
                    process.kill()
                    await process.wait()
                except Exception:
                    pass
            self.record_failure()
            return AgentResponse(
                id=req_id,
                route="opencode",
                status=EngineResult.FAILED.value,
                content="OpenCode request timed out",
                execution_time_ms=elapsed_ms,
                error="timeout",
                metadata={"engine": "opencode"},
            )
        except Exception as exc:
            elapsed_ms = round((time.monotonic() - start) * 1000, 2)
            self.record_failure()
            logger.exception("Unexpected error in OpenCode adapter submit")
            return AgentResponse(
                id=req_id,
                route="opencode",
                status=EngineResult.FAILED.value,
                content=f"OpenCode adapter error: {exc}",
                execution_time_ms=elapsed_ms,
                error=str(exc),
                metadata={"engine": "opencode"},
            )
        finally:
            self._active_processes.pop(req_id, None)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass
            if self.status == EngineStatus.BUSY:
                self.status = EngineStatus.IDLE

    def _parse_opencode_response(self, response_data: Dict[str, Any], request: AgentRequest) -> AgentResponse:
        req_id = request.id or request.task_id or "jarvis-session"
        if not isinstance(response_data, dict):
            return AgentResponse(
                id=req_id,
                route="opencode",
                status=EngineResult.FAILED.value,
                content="Invalid OpenCode response payload",
                error="invalid_payload",
                metadata={"engine": "opencode"},
            )
        if "result" in response_data and isinstance(response_data["result"], dict):
            result = response_data["result"]
            return AgentResponse(
                id=req_id,
                content=str(result.get("content", "")),
                intent=str(result.get("intent", "UNKNOWN")),
                route=str(result.get("route", "opencode")),
                status=str(result.get("status", EngineResult.OK.value)),
                execution_time_ms=float(result.get("execution_time_ms", 0.0) or 0.0),
                tokens_used=int(result.get("tokens_used", 0) or 0),
                approved=bool(result.get("approved", request.approved)),
                metadata={"engine": "opencode"},
            )
        if "error" in response_data:
            err = response_data["error"]
            msg = err.get("message", "OpenCode error") if isinstance(err, dict) else str(err)
            return AgentResponse(
                id=req_id,
                content=msg,
                intent="ERROR",
                route="opencode",
                status=EngineResult.FAILED.value,
                error=msg,
                metadata={"engine": "opencode"},
            )
        return AgentResponse(
            id=req_id,
            content="Unrecognized OpenCode response format",
            intent="PARSE_ERROR",
            route="opencode",
            status=EngineResult.FAILED.value,
            error="unrecognized_format",
            metadata={"engine": "opencode"},
        )

    def cancel(self, request_id: str) -> bool:
        """Cancel a pending or active OpenCode request."""
        logger.info("OpenCode cancellation requested: %s", request_id)
        self._cancelled_ids.add(request_id)
        proc = self._active_processes.get(request_id)
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                return True
            except Exception as exc:
                logger.warning("Failed to terminate OpenCode process %s: %s", request_id, exc)
                return False
        return True

    def get_status(self) -> Dict[str, Any]:
        return {
            "name": self.config.name if self.config else "opencode",
            "status": self.status.value,
            "enabled": bool(self.config.enabled),
            "available": self.is_available(),
            "opencode_path": self._opencode_path,
            "sandbox_verified": self.sandbox_verified,
            "session_token": None,  # never expose session tokens in status
            "session_id": self.session_id or None,
            "request_count": self.request_count,
            "error_count": self.error_count,
            "circuit_breaker_count": self.circuit_breaker_count,
            "can_accept": self.can_accept(),
            "active_requests": len(self._active_processes),
        }


def create_opencode_adapter(config: Optional[EngineConfig] = None) -> OpenCodeAdapter:
    return OpenCodeAdapter(config=config)


OpencodeAdapter = OpenCodeAdapter
