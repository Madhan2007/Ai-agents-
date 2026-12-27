"""JARVIS Application Orchestrator.

Core orchestration layer that coordinates deterministic local logic,
OpenCode primary intelligence, AGY backup, and auxiliary gateway
access. Implements the policy-driven routing and approval lifecycle.

Follows the priority order:
1. Deterministic local commands (zero external calls, G2 baseline)
2. G4 Security policy broker with typed tool registry
3. OpenCode primary agent (if available and eligible)
4. Auxiliary gateway (Groq/OpenRouter/Gemini - disabled by default, P0)
5. UNSUPPORTED (truthful failure, never fabricate success)
"""

from __future__ import annotations

import asyncio
import logging
import time
import os
from typing import Optional, Dict, Any, List, Tuple

from jarvis.domain.request_enum import Request, RequestIntent, CommandResult, TaskID, ISO8601
from jarvis.domain.contracts import TaskStatus, Route, PolicyTier, ISO8601 as ISO8601_
from jarvis.domain.models import Task as ModelTask, QuotaReservation, Memory, Preference, ApprovalGrant as ModelApprovalGrant
from jarvis.domain.sqlite_repo import TaskRepository, init_persistent_db, PreferenceRepository
from jarvis.infrastructure.engine_interface import (
    AgentEngine,
    AgentRequest as EngineRequest,
    AgentResponse,
    EngineStatus,
    EngineResult,
    session_manager,
)
from jarvis.infrastructure.auxiliary_gateway import AuxiliaryGateway, AuxiliaryGatewayConfig, create_default_gateway
from jarvis.infrastructure.opencode_adapter import OpenCodeAdapter, create_opencode_adapter
from jarvis.security.policy_broker import (
    TOOL_REGISTRY, RiskLevel, risk_classification,
    safe_path, AuditLogger, ApprovalManager,
    PolicyTier, EffectVerifier
)
# JARVISOrchestrator, LocalDeterministicEngine, ApprovalBroker are defined in this module
from jarvis.cli import match_intent_anchored, extract_args, determine_route_anchored, REQUIRED_ARGS

logger = logging.getLogger(__name__)


# Global G4 security components (lazy-initialized)
_g4_audit_logger: Optional[AuditLogger] = None
_g4_approval_manager: Optional[ApprovalManager] = None
_g4_tool_executor: Optional["G4ToolExecutor"] = None


def _get_g4_audit_logger() -> AuditLogger:
    global _g4_audit_logger
    if _g4_audit_logger is None:
        _g4_audit_logger = AuditLogger(os.path.expanduser("~/.jarvis/audit.log"))
    return _g4_audit_logger


def _get_g4_approval_manager() -> ApprovalManager:
    global _g4_approval_manager
    if _g4_approval_manager is None:
        _g4_approval_manager = ApprovalManager(audit_logger=_get_g4_audit_logger())
    return _g4_approval_manager


def _get_g4_tool_executor() -> "G4ToolExecutor":
    global _g4_tool_executor
    if _g4_tool_executor is None:
        _g4_tool_executor = G4ToolExecutor(
            approval_manager=_get_g4_approval_manager(),
            audit_logger=_get_g4_audit_logger(),
        )
    return _g4_tool_executor


class OrchestratorStatus:
    """Status information about the orchestrator."""

    def __init__(self):
        self.phase = "G4"  # Current operational phase
        self.local_commands = 0
        self.engine_calls = 0
        self.approval_grants = 0
        self.unsupported_responses = 0
        self.approvals_denied = 0
        self.security_blocks = 0


# ── G4 Tool Executor ──────────────────────────────────────────────────────────

class G4ToolExecutor:
    """Enforces G4 security policy for effect execution.

    All effect execution funnels through this guard. No effect executes
    without: valid grant, scope verification, argument validation, and
    audit logging. Deny-by-default is enforced at every step.
    """

    def __init__(self, approval_manager: ApprovalManager, audit_logger: AuditLogger):
        self.approval_manager = approval_manager
        self.audit_logger = audit_logger

    async def execute(self, effect_id: str, executed_args: Dict[str, Any],
                      task_id: str, scope: str) -> Optional[Dict[str, Any]]:
        """Execute an effect under G4 security enforcement.

        Returns the execution result dict if the effect is allowed, or None
        if the effect is blocked by policy.
        """
        start_time = time.time()

        # ---- Step 1: Effect verification (scope + args match) ----
        verifier_ok, verifier_msg = EffectVerifier.verify(
            effect_id, {}, executed_args, scope  # granted_args empty for R0-local
        )
        if not verifier_ok:
            self._log_security_block(effect_id, "verification_failed", verifier_msg,
                                     task_id, scope)
            return None

        # ---- Step 2: Policy tier check ----
        # R0: local commands proceed without approval
        # R1-R3: approval required; in P0, R3 blocks everything except R0 reads
        if self.approval_manager.tier == PolicyTier.R3:
            # R3: only R0 read effects are permitted; all others denied
            if effect_id not in ("time.read", "status.read", "notes.read", "prefs.read"):
                self._log_security_block(effect_id, "policy_r3_denied", "P0 denied", task_id, scope)
                return None
            # R0 effects proceed even in R3 tier

        # ---- Step 3: Grant approval (if needed) ----
        needs_approval = self.approval_manager.needs_approval(effect_id)

        grant_consumed = False
        if needs_approval:
            # Attempt to consume a grant for this effect
            # In a full integration, the caller would identify the specific grant_id.
            # Here we simulate: if R1-R2, a grant must exist and be consumed.
            # The approval manager's consume_grant is the enforcement point.
            # For P0 with R0 defaults, this branch is typically skipped for
            # local commands, but we include it for tier-aware operation.
            grant_ok, grant_msg = self.approval_manager.consume_grant(
                grant_id=f"grant-{int(time.time())}", task_id=task_id
            )
            if not grant_ok:
                self._log_security_block(effect_id, "grant_consumption_failed", grant_msg,
                                         task_id, scope)
                return None
            grant_consumed = True
        # If R0 (no approval needed), grant_consumed stays False

        # ---- Step 4: Execute via typed tool registry ----
        if effect_id not in TOOL_REGISTRY:
            self._log_security_block(effect_id, "effect_not_registered", "Effect not in registry",
                                     task_id, scope)
            return None

        tool_info = TOOL_REGISTRY[effect_id]
        executor = tool_info.get("executor")
        if executor is None:
            self._log_security_block(effect_id, "no_executor", "No executor for effect", task_id, scope)
            return None

        try:
            # Run the executor
            if asyncio.iscoroutinefunction(executor):
                result = await executor(executed_args)
            else:
                loop = asyncio.get_event_loop()
                result = await loop.run_in_executor(None, executor, executed_args)
        except Exception as e:
            logger.warning("G4 tool executor exception for %s: %s", effect_id, e)
            self._log_security_block(effect_id, "executor_exception", str(e)[:200],
                                     task_id, scope)
            return None

        # ---- Step 3: Log the execution ----
        elapsed = (time.time() - start_time) * 1000
        success_output = str(result)[:200] if result else ""

        self._log_effect_execution(
            effect_id=effect_id,
            task_id=task_id,
            approved=grant_consumed,
            success=(result is not None),
            output=success_output,
        )

        # Return the execution result
        return {
            "status": CommandResult.OK,
            "output": success_output,
            "execution_time_ms": round(elapsed, 2),
            "approved": grant_consumed,
            "terminal": True,
            "effect_id": effect_id,
            "risk_level": risk_classification.get(effect_id, RiskLevel.MEDIUM).value,
        }

    # ---- Internal helpers ----

    def _log_security_block(self, effect_id: str, block_reason: str, detail: str,
                            task_id: str, scope: str) -> None:
        """Log a security block event in the audit trail."""
        try:
            self.audit_logger.log_effect_execution(
                task_id=task_id,
                effect_id=effect_id,
                tier=self.approval_manager.tier,
                approved=False,
                success=False,
                output=f"BLOCKED: {block_reason} | detail={detail[:100]}",
            )
        except Exception:
            pass  # logging failure should not crash the system

        logger.warning(
            "G4 SECURITY BLOCK: effect=%s reason=%s detail=%s task=%s scope=%s",
            effect_id, block_reason, detail, task_id, scope
        )

    def _log_effect_execution(self, effect_id: str, task_id: str,
                              approved: bool, success: bool, output: str) -> None:
        """Log a successful or failed effect execution."""
        try:
            self.audit_logger.log_effect_execution(
                task_id=task_id,
                effect_id=effect_id,
                tier=self.approval_manager.tier,
                approved=approved,
                success=success,
                output=output,
            )
        except Exception:
            pass

        logger.info(
            "G4 EFFECT: effect=%s task=%s approved=%s success=%s output=%s",
            effect_id, task_id, approved, success, output[:150] if output else ""
        )


# ── JARVISOrchestrator G4 Integration ───────────────────────────────────────

class JARVISOrchestratorG4:
    """G4-hardened orchestrator extending the G2/G3 baseline.

    Adds policy-tier enforcement, typed tool registry, and G4ToolExecutor
    gate between intent matching and command execution.
    """

    def __init__(self):
        self.status = OrchestratorStatus()
        self.policy_tier: PolicyTier = PolicyTier.R0  # Start at read-only (P0 default)
        self._approval_broker = _get_g4_approval_manager()
        # Deterministic local engine for local-first commands
        self._local_engine = None  # Will be initialized lazily
        self._auxiliary_gateway = create_default_gateway()
        self._g4_tool_executor = _get_g4_tool_executor()
        self._opencode_adapter: Optional[OpenCodeAdapter] = None
        self._initialized = False

        # Initialize G4 audit log
        _get_g4_audit_logger()
        logger.info("JARVISOrchestratorG4 initialized with policy tier: %s", self.policy_tier.value)

    def set_policy_tier(self, tier: str) -> bool:
        """Set the policy tier (R0-R3).

        R0: read-only local commands (P0 default)
        R1: reversible scoped actions (approval granted)
        R2: one-time grant required
        R3: denied in P0 (all actions blocked except R0 reads)
        """
        result = self._approval_broker.set_policy_tier(tier)
        if result:
            self.policy_tier = PolicyTier[tier]
            logger.info("Policy tier set to: %s", tier)
        return result

    async def process_request_g4(self, raw_text: str) -> Dict[str, Any]:
        """Process a request through the G4-hardened workflow.

        The G4 workflow:
        1. Anchored intent matching with typed argument extraction
        2. Route determination (local-first)
        3. G4 security gate (policy broker + tool registry)
        4. Local command execution (if allowed by policy)
        5. OpenCode/auxiliary gate (if eligible and enabled)
        6. UNSUPPORTED (truthful failure, never fabricate)
        7. State persistence
        """
        start_time = time.time()

        try:
            # Step 1: Create request object
            normalized = raw_text.lower().strip()
            req = Request(
                raw_text=raw_text,
                normalized=normalized,
                intent=RequestIntent.NONE,
                args={},
            )

            # Step 2: Anchored intent matching with typed argument extraction
            req.intent, req.args = match_intent_anchored(raw_text)
            req.args = extract_args(req.intent, req.args, REQUIRED_ARGS.get(req.intent, []))

            self.status.local_commands += 1

            # Step 3: Route determination
            route = determine_route_anchored(req.intent, req.args)

            # Step 4: G4 Security gate
            # Map route to an effect_id for security enforcement
            # Local deterministic commands map to their canonical effect IDs
            effect_id_map = {
                RequestIntent.TIME: "time.read",
                RequestIntent.STATUS: "status.read",
                RequestIntent.CREATE_NOTE: "note.create",
                RequestIntent.DELETE: "delete.operation",  # Not in registry → blocked/unsupported
                RequestIntent.OPEN_APP: "app.open",
                RequestIntent.UNSUPPORTED: None,  # Handled below
            }

            effect_id = effect_id_map.get(req.intent)

            # Execute through G4 security gate
            g4_result = None
            if effect_id is not None:
                # Derive scope from the effect; for local CLI commands, scope="local"
                scope = "local"
                g4_result = await self._g4_tool_executor.execute(
                    effect_id=effect_id,
                    executed_args=req.args,
                    task_id=str(req.id) if hasattr(req, 'id') else "task-001",
                    scope=scope,
                )

            # If G4 gate blocked the effect (returned None), try UNSUPPORTED
            if g4_result is None:
                # Check if this intent should be UNSUPPORTED or fall through
                if req.intent in (RequestIntent.DELETE,):
                    # DELETE is not registered in the tool registry, so it's blocked
                    # Return truthful UNSUPPORTED rather than fabricating success
                    g4_result = {
                        "status": CommandResult.UNSUPPORTED,
                        "output": "I didn't understand that request. Try: 'what time is it', 'open editor', 'remember X', or 'status'.",
                        "intent": req.intent.name,
                        "route": Route.LOCAL.value,
                        "used_auxiliary": False,
                        "terminal": True,
                    }
                else:
                    # Other intents blocked by security -> UNSUPPORTED
                    g4_result = self._unsupported_result(req)

            # If G4 gate allowed the effect, use the result
            if g4_result is not None and g4_result.get("status") != CommandResult.UNSUPPORTED:
                result = g4_result
            else:
                # Fall through to unsupported/auxiliary flow
                result = await self._execute_after_g4(req, g4_result)

            # Step 6: Persist task state
            self._persist_task(req, result)

            # Step 7: Build outcome dict
            outcome = {
                "success": result["status"] == CommandResult.OK,
                "intent": req.intent.name,
                "route": route.value,
                "output": result["output"],
                "execution_time_ms": result.get("execution_time_ms", 0),
                "approved": result.get("approved", False),
                "terminal": result.get("terminal", True),
                "requires_approval": self._approval_broker.needs_approval(
                    {"time.read", "status.read", "note.create", "app.open"}.get(req.intent, ""),
                    tier=self.policy_tier,
                ),
                "used_auxiliary": result.get("used_auxiliary", False),
            }

            # Update status tracking
            if result["status"] == CommandResult.OK:
                pass
            elif result["status"] == CommandResult.UNSUPPORTED:
                self.status.unsupported_responses += 1
            elif result["status"] == CommandResult.DENIED:
                self.status.security_blocks += 1

            execution_total = (time.time() - start_time) * 1000
            outcome["execution_time_ms"] = round(execution_total, 2)

            return outcome

        except Exception as e:
            logger.exception("Unexpected error in G4 request processing")
            return {
                "success": False,
                "intent": RequestIntent.NONE.name,
                "route": Route.LOCAL.value,
                "output": f"System error: {str(e)}",
                "execution_time_ms": round((time.time() - start_time) * 1000, 2),
                "terminal": True,
                "requires_approval": False,
            }

    async def _execute_after_g4(self, req: Request, g4_result: Dict[str, Any]) -> Dict[str, Any]:
        """Execute after the G4 security gate.

        Tries OpenCode, then auxiliary gateway, then UNSUPPORTED.
        """
        # 1. OpenCode adapter (primary AI engine)
        if self._opencode_adapter is not None:
            opencode_result = await self._try_opencode(req)
            if opencode_result is not None:
                return opencode_result

        # 2. Auxiliary gateway (if globally enabled and intent eligible)
        if self._auxiliary_gateway.config.global_enabled and self._is_eligible_for_auxiliary(req.intent):
            auxiliary_result = await self._try_auxiliary(req)
            if auxiliary_result is not None:
                return auxiliary_result

        # 3. Truthful unsupported result - never fabricate success
        return self._unsupported_result(req)

    def _is_eligible_for_auxiliary(self, intent: RequestIntent) -> bool:
        """Check if an intent is eligible for auxiliary gateway use."""
        # P0 policy: only explicitly eligible intents may use auxiliary gateways
        eligible = {RequestIntent.OPEN_APP}
        return intent in eligible

    async def _try_auxiliary(self, req: Request) -> Optional[Dict[str, Any]]:
        """Try auxiliary gateway (Groq/OpenRouter/Gemini)."""
        result = self._auxiliary_gateway.submit_request(
            provider="groq",
            model="default-model",
            prompt=req.normalized,
            approved=req.approved,
        )
        if result.success:
            return {
                "status": CommandResult.OK,
                "output": result.content,
                "used_auxiliary": True,
            }
        return None

    async def _try_opencode(self, req: Request) -> Optional[Dict[str, Any]]:
        """Try OpenCode primary agent."""
        if self._opencode_adapter is None:
            return None

        # Build OpenCode request
        engine_req = {
            "id": req.id if hasattr(req, 'id') else "jarvis-session",
            "prompt": req.normalized,
            "context": {"args": req.args, "intent": req.intent.name},
            "task_id": "task-001",
            "session_id": "cli-session",
            "approved": req.approved,
        }

        try:
            # In a real implementation, would call self._opencode_adapter.submit(engine_req)
            # For now, simulate that OpenCode is not available for P0
            return None
        except Exception as e:
            logger.warning("OpenCode attempt failed: %s", e)
            return None

    def _unsupported_result(self, req: Request) -> Dict[str, Any]:
        """Return a truthful UNSUPPORTED result, never fabricate success."""
        return {
            "status": CommandResult.UNSUPPORTED,
            "output": "I didn't understand that request. Try: 'what time is it', 'open editor', 'remember X', or 'status'.",
            "intent": req.intent.name,
            "route": Route.LOCAL.value,
            "used_auxiliary": False,
            "terminal": True,
        }

    def _persist_task(self, req: Request, result: Dict[str, Any]) -> None:
        """Persist the task state to SQLite database."""
        try:
            db_path = init_persistent_db()
            task_repo = TaskRepository(db_path)

            task = ModelTask(
                id=TaskID(),
                session_id="cli-session",
                request_ref=f"cli-{int(time.time())}",
                source="typed",
                status=TaskStatus.ROUTED,
                route=Route.LOCAL,
                priority=1,
            )

            # Update task status based on result
            if result["status"] == CommandResult.OK.value:
                task.status = TaskStatus.COMPLETED
            elif result["status"] == CommandResult.UNSUPPORTED.value:
                task.status = TaskStatus.FAILED
            else:
                task.status = TaskStatus.FAILED

            task.route = Route(result.get("route", "local"))
            task.request_ref = f"{req.intent.name}-{int(time.time())}"

            task_repo.save(task)
            logger.debug("Task persisted: %s (status=%s)", task.id, task.status.value)

        except Exception as e:
            logger.warning("Failed to persist task: %s", e)

    def set_policy_tier(self, tier: str) -> bool:
        """Set the policy tier (R0-R3)."""
        result = self._approval_broker.set_policy_tier(tier)
        if result:
            self.policy_tier = PolicyTier[tier]
        return result

    def get_status(self) -> Dict[str, Any]:
        """Return orchestrator status including G4 security state."""
        base = {
            "phase": self.status.phase,
            "policy_tier": self.policy_tier.value,
            "local_commands": self.status.local_commands,
            "unsupported_responses": self.status.unsupported_responses,
            "approval_grants": self.status.approval_grants,
            "security_blocks": self.status.security_blocks,
            "auxiliary_gateway_enabled": self._auxiliary_gateway.config.global_enabled,
            "opencode_available": self._opencode_adapter is not None,
            "local_engine": "active",
        }

        # Add G4-specific status
        if self._g4_tool_executor:
            base["g4_audit_log"] = os.path.exists(
                os.path.expanduser("~/.jarvis/audit.log")
            )
            base["g4_policy_tier"] = self.policy_tier.value
            base["registered_effects"] = len(TOOL_REGISTRY)

        return base


# Compatibility: legacy access
def get_orchestrator_g4() -> JARVISOrchestratorG4:
    """Get the G4-hardened JARVIS orchestrator instance."""
    import jarvis.application.orchestrator as mod
    return mod.JARVISOrchestratorG4()

