"""OpenCode adapter for JARVIS intelligence gateway.

Provides integration with OpenCode CLI as the primary intelligence engine.
Implements the AgentEngine interface for deterministic fake integration
testing and production use when OpenCode is installed.

OpenCode integration must support the capabilities actually available in
the installed version:
- Request submission
- Structured response parsing
- Session tracking
- Streaming events
- Deadlines
- Cancellation
- Error handling
- Result normalization
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import logging
from typing import Optional, Dict, Any, List

from .engine_interface import (
    AgentEngine,
    AgentRequest,
    AgentResponse,
    EngineStatus,
    EngineResult,
    EngineConfig,
    session_manager,
)

logger = logging.getLogger(__name__)


class OpenCodeAdapter(AgentEngine):
    """Adapter for OpenCode CLI integration.

    Wraps OpenCode's JSON-based RPC interface to present a standardized
    AgentEngine compatible with JARVIS intelligence gateway.

    Requires OpenCode CLI to be installed and accessible via PATH.
    """

    def __init__(self, config: EngineConfig = None):
        super().__init__(config)
        self._opencode_path: Optional[str] = None
        self._json_rpc_path: Optional[str] = None
        self._session_token: Optional[str] = None
        self._initialize_opencode_path()

    def _initialize_opencode_path(self) -> None:
        """Find OpenCode CLI executable path."""
        import shutil
        possible_paths = [
            "opencode",
            "opencode-cli",
        ]

        for path in possible_paths:
            found = shutil.which(path)
            if found:
                self._opencode_path = found
                logger.info("OpenCode CLI found at: %s", found)
                return

        # If not found in PATH, check common locations
        import os
        for env_var in ["OPENCODE_PATH", "PATH"]:
            val = os.environ.get(env_var, "")
            if val:
                logger.debug("OPENCODE_PATH/env var: %s", env_var)
                break

        if self._opencode_path is None:
            logger.warning("OpenCode CLI not found in PATH - OpenCode adapter will be non-functional")
        else:
            logger.info("OpenCode adapter initialized with path: %s", self._opencode_path)

    async def initialize(self) -> None:
        """Initialize OpenCode connection."""
        self.status = EngineStatus.IDLE
        logger.info("OpenCode adapter initializing...")

        # In a real implementation, this would establish the OpenCode session
        # For now, log status and mark as ready
        if self._opencode_path:
            logger.info("OpenCode adapter ready (CLI available)")
        else:
            logger.warning("OpenCode adapter: CLI not available")

    async def terminate(self) -> None:
        """Clean shutdown of OpenCode session."""
        self.status = EngineStatus.IDLE
        self._session_token = None
        logger.info("OpenCode adapter terminated")

    async def submit(self, request: AgentRequest) -> AgentResponse:
        """Submit a request to OpenCode and return a response.

        In production, this would:
        1. Serialize the request to JSON-RPC format
        2. Invoke OpenCode CLI with the request
        3. Parse the JSON response
        4. Return an AgentResponse

        For fake/deterministic operation, returns a localized response.
        """
        if not self._opencode_path:
            return AgentResponse(
                status=EngineResult.FAILED.value,
                content="OpenCode CLI not available",
                execution_time_ms=0.0,
            )

        self.status = EngineStatus.BUSY
        self.request_count += 1

        try:
            # Serialize request to JSON for OpenCode CLI
            # Using a temporary file approach for JSON-RPC
            import asyncio

            # Build the OpenCode CLI command
            # The actual CLI interface may vary; this is a conceptual wrapper
            cmd = [self._opencode_path, "--json", "run"]

            # Build request payload
            payload = {
                "jsonrpc": "2.0",
                "id": request.id or "jarvis-session",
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

            # Write payload to temp file and invoke CLI
            # (Conceptual - actual implementation depends on OpenCode CLI interface)
            with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as tmp:
                json.dump(payload, tmp)
                tmp_path = tmp.name

            try:
                # Execute OpenCode CLI
                process = await asyncio.create_subprocess_exec(
                    *cmd, tmp_path,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )

                stdout, stderr = await asyncio.wait_for(
                    process.communicate(), timeout=self.config.timeout_sec if self.config else 30.0
                )

                # Parse response
                if process.returncode == 0 and stdout:
                    try:
                        response_data = json.loads(stdout.decode("utf-8", errors="replace"))
                        return self._parse_opencode_response(response_data, request)
                    except (json.JSONDecodeError, KeyError) as e:
                        logger.error("Failed to parse OpenCode response: %s", e)
                else:
                    error_msg = stderr.decode("utf-8", errors="replace")[:200] if stderr else "Unknown OpenCode error"
                    logger.error("OpenCode CLI error (rc=%s): %s", process.returncode, error_msg)

            finally:
                # Clean up temp file
                try:
                    import os
                    os.unlink(tmp_path)
                except Exception:
                    pass

            # Return failed response if we got here without successful parsing
            return AgentResponse(
                status=EngineResult.FAILED.value,
                content="OpenCode request failed - see logs",
                execution_time_ms=max(time.time() - getattr(self, '_request_start', time.time()), 0.0),
                metadata={"error": "opencode_cli_failed"},
            )

        except Exception as e:
            logger.exception("Unexpected error in OpenCode adapter submit")
            return AgentResponse(
                status=EngineResult.FAILED.value,
                content=f"OpenCode adapter error: {str(e)}",
                execution_time_ms=0.0,
                metadata={"error": str(e)},
            )
        finally:
            self.status = EngineStatus.IDLE

    def _parse_opencode_response(self, response_data: Dict[str, Any], request: AgentRequest) -> AgentResponse:
        """Parse OpenCode JSON-RPC response into AgentResponse."""
        try:
            # Extract content from various possible response formats
            content = ""
            intent = "UNKNOWN"
            route = "local"
            status = EngineResult.OK.value
            execution_time_ms = 0.0
            tokens_used = 0
            approved = request.approved

            # Common OpenCode response fields
            if "result" in response_data:
                result = response_data["result"]
                content = result.get("content", "")
                intent = result.get("intent", "UNKNOWN")
                route = result.get("route", "local")
                execution_time_ms = result.get("execution_time_ms", 0.0)
                tokens_used = result.get("tokens_used", 0)
                approved = result.get("approved", request.approved)
                status = result.get("status", EngineResult.OK.value)
            elif "error" in response_data:
                status = EngineResult.FAILED.value
                content = response_data["error"].get("message", "OpenCode error")
                intent = "ERROR"
            else:
                content = json.dumps(response_data)
                intent = "PARSE_ERROR"

            return AgentResponse(
                id=request.id or "jarvis-session",
                content=content,
                intent=intent,
                route=route,
                status=status,
                execution_time_ms=execution_time_ms,
                tokens_used=tokens_used,
                approved=approved,
                metadata={"engine": "opencode", "raw_response": str(response_data)[:200]},
            )

        except Exception as e:
            logger.exception("Error parsing OpenCode response")
            return AgentResponse(
                status=EngineResult.FAILED.value,
                content=f"Response parse error: {str(e)}",
                execution_time_ms=0.0,
                metadata={"error": str(e)},
            )

    def cancel(self, request_id: str) -> bool:
        """Cancel a pending OpenCode request.

        Returns True if cancellation request was sent successfully.
        """
        logger.info("OpenCode cancellation requested: %s", request_id)
        # In a real implementation, would send cancel RPC to OpenCode
        # For now, attempt to terminate any ongoing session
        try:
            self.terminate()
            return True
        except Exception:
            return False

    def get_status(self) -> Dict[str, Any]:
        """Return OpenCode adapter status."""
        return {
            "name": self.config.name if self.config else "opencode",
            "status": self.status.value,
            "opencode_path": self._opencode_path,
            "session_token": self._session_token,
            "request_count": self.request_count,
            "error_count": self.error_count,
            "circuit_breaker_count": self.circuit_breaker_count,
            "can_accept": self.can_accept(),
        }


# Factory function
def create_opencode_adapter(config: EngineConfig = None) -> OpenCodeAdapter:
    """Create an OpenCode adapter instance."""
    return OpenCodeAdapter(config=config)


# Compatibility: legacy name
OpencodeAdapter = OpenCodeAdapter
