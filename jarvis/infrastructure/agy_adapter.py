"""Antigravity (AGY) backup adapter for JARVIS intelligence gateway.

Provides integration with AGY CLI strictly as the backup agent engine behind
OpenCode. Implements the AgentEngine interface with fail-closed behavior,
bounded timeouts, and process cancellation.

Security & reliability guarantees:
- Backup role only; activated after OpenCode failure and safe reconciliation.
- Fails closed when CLI is missing, disabled, timed out, or cancelled.
- Never fabricates responses or bypasses native sandbox / permission controls.
- Marks sandbox_verified=False until explicitly verified (E02/E05/E06 gates).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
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


class AGYAdapter(AgentEngine):
    """Adapter for Antigravity (AGY) CLI integration (backup agent engine)."""

    def __init__(
        self,
        config: Optional[EngineConfig] = None,
        binary_path: Optional[str] = None,
        sandbox_verified: bool = False,
    ):
        super().__init__(config or EngineConfig(name="agy"))
        self._agy_path: Optional[str] = binary_path
        self.sandbox_verified: bool = sandbox_verified
        self._active_processes: Dict[str, asyncio.subprocess.Process] = {}
        self._cancelled_ids: Set[str] = set()
        if self._agy_path is None:
            self._discover_binary()

    def _discover_binary(self) -> None:
        found = shutil.which("agy")
        if found:
            self._agy_path = found
            logger.info("AGY CLI found at: %s", found)
            return
        for extra in ("/opt/homebrew/bin/agy", "~/.local/bin/agy"):
            expanded = os.path.expanduser(extra)
            if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
                self._agy_path = expanded
                logger.info("AGY CLI found at: %s", expanded)
                return
        logger.warning("AGY CLI not found in PATH - backup adapter unavailable")

    async def initialize(self) -> None:
        self.status = EngineStatus.IDLE

    async def terminate(self) -> None:
        for req_id in list(self._active_processes.keys()):
            self.cancel(req_id)
        self.status = EngineStatus.IDLE

    def is_available(self) -> bool:
        return bool(self.config.enabled and self._agy_path)

    async def submit(self, request: AgentRequest) -> AgentResponse:
        req_id = request.id or request.task_id or "jarvis-agy-session"
        if not self.config.enabled:
            return AgentResponse(
                id=req_id,
                route="agy",
                status=EngineResult.DENIED.value,
                content="AGY backup engine is disabled",
                error="agy_disabled",
            )
        if not self._agy_path:
            return AgentResponse(
                id=req_id,
                route="agy",
                status=EngineResult.FAILED.value,
                content="AGY CLI not available",
                error="agy_unavailable",
            )
        if not self.can_accept():
            return AgentResponse(
                id=req_id,
                route="agy",
                status=EngineResult.DENIED.value,
                content="AGY backup engine circuit breaker or cooldown active",
                error="agy_circuit_breaker",
            )
        if req_id in self._cancelled_ids:
            self._cancelled_ids.discard(req_id)
            return AgentResponse(
                id=req_id,
                route="agy",
                status=EngineResult.CANCELLED.value,
                content="AGY request cancelled before dispatch",
                error="cancelled",
            )

        self.status = EngineStatus.BUSY
        self.request_count += 1
        start = time.monotonic()
        process: Optional[asyncio.subprocess.Process] = None

        try:
            cmd: List[str] = [self._agy_path, "--headless", "--json"]
            if request.prompt:
                cmd.extend(["--prompt", request.prompt])

            process = await asyncio.create_subprocess_exec(
                *cmd,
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
                    route="agy",
                    status=EngineResult.CANCELLED.value,
                    content="AGY request cancelled",
                    execution_time_ms=elapsed_ms,
                    error="cancelled",
                )

            if process.returncode == 0 and stdout:
                try:
                    data = json.loads(stdout.decode("utf-8", errors="replace"))
                    content = ""
                    if isinstance(data, dict):
                        if "result" in data and isinstance(data["result"], dict):
                            content = str(data["result"].get("content", ""))
                        else:
                            content = str(data.get("content", data.get("output", "")))
                    if not content:
                        self.record_failure()
                        return AgentResponse(
                            id=req_id,
                            route="agy",
                            status=EngineResult.FAILED.value,
                            content="Empty response from AGY CLI",
                            execution_time_ms=elapsed_ms,
                            error="empty_response",
                            metadata={"engine": "agy"},
                        )
                    self.record_success()
                    return AgentResponse(
                        id=req_id,
                        route="agy",
                        status=EngineResult.OK.value,
                        content=content,
                        execution_time_ms=elapsed_ms,
                        approved=request.approved,
                        metadata={"engine": "agy"},
                    )
                except (json.JSONDecodeError, TypeError) as exc:
                    self.record_failure()
                    return AgentResponse(
                        id=req_id,
                        route="agy",
                        status=EngineResult.FAILED.value,
                        content="Malformed response from AGY CLI",
                        execution_time_ms=elapsed_ms,
                        error=f"parse_error:{exc}",
                        metadata={"engine": "agy"},
                    )

            self.record_failure()
            error_msg = stderr.decode("utf-8", errors="replace")[:200] if stderr else f"rc={process.returncode}"
            return AgentResponse(
                id=req_id,
                route="agy",
                status=EngineResult.FAILED.value,
                content="AGY request failed",
                execution_time_ms=elapsed_ms,
                error=error_msg,
                metadata={"engine": "agy", "returncode": process.returncode},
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
                route="agy",
                status=EngineResult.FAILED.value,
                content="AGY request timed out",
                execution_time_ms=elapsed_ms,
                error="timeout",
                metadata={"engine": "agy"},
            )
        except Exception as exc:
            elapsed_ms = round((time.monotonic() - start) * 1000, 2)
            self.record_failure()
            return AgentResponse(
                id=req_id,
                route="agy",
                status=EngineResult.FAILED.value,
                content=f"AGY adapter error: {exc}",
                execution_time_ms=elapsed_ms,
                error=str(exc),
                metadata={"engine": "agy"},
            )
        finally:
            self._active_processes.pop(req_id, None)
            if self.status == EngineStatus.BUSY:
                self.status = EngineStatus.IDLE

    def cancel(self, request_id: str) -> bool:
        logger.info("AGY cancellation requested: %s", request_id)
        self._cancelled_ids.add(request_id)
        proc = self._active_processes.get(request_id)
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                return True
            except Exception as exc:
                logger.warning("Failed to terminate AGY process %s: %s", request_id, exc)
                return False
        return True

    def get_status(self) -> Dict[str, Any]:
        return {
            "name": self.config.name if self.config else "agy",
            "status": self.status.value,
            "enabled": bool(self.config.enabled),
            "available": self.is_available(),
            "agy_path": self._agy_path,
            "sandbox_verified": self.sandbox_verified,
            "session_id": self.session_id or None,
            "request_count": self.request_count,
            "error_count": self.error_count,
            "circuit_breaker_count": self.circuit_breaker_count,
            "can_accept": self.can_accept(),
            "active_requests": len(self._active_processes),
        }


def create_agy_adapter(config: Optional[EngineConfig] = None) -> AGYAdapter:
    return AGYAdapter(config=config)
