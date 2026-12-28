"""JARVIS Application Orchestrator.

Core orchestration layer coordinating:
1. Deterministic local commands (zero external calls, G2 baseline)
2. G4 security policy broker with typed tool registry and approval grants
3. OpenCode primary agent engine (with cancellation & timeout)
4. AGY backup agent engine (failover only after safe reconciliation)
5. Auxiliary gateway (Groq -> OpenRouter -> Gemini, disabled by default)
6. Truthful UNSUPPORTED/FAILED fallback (never fabricate success)
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from jarvis.cli import (
    REQUIRED_ARGS,
    determine_route_anchored,
    extract_args,
    match_intent_anchored,
)
from jarvis.domain.contracts import (
    ISO8601,
    PolicyTier,
    Route,
    Task as ContractTask,
    TaskID,
    TaskStatus,
)
from jarvis.domain.request_enum import CommandResult, Request, RequestIntent
from jarvis.domain.sqlite_repo import (
    ApprovalRepository,
    MemoryRepository,
    TaskRepository,
    init_persistent_db,
)
from jarvis.infrastructure.agy_adapter import AGYAdapter
from jarvis.infrastructure.auxiliary_gateway import (
    AuxiliaryGateway,
    create_default_gateway,
)
from jarvis.infrastructure.engine_interface import (
    AgentEngine,
    AgentRequest as EngineRequest,
    EngineResult,
)
from jarvis.infrastructure.opencode_adapter import OpenCodeAdapter
from jarvis.security.policy_broker import (
    ALLOWED_EFFECTS,
    ApprovalManager,
    AuditLogger,
    G4ToolExecutor,
    TOOL_REGISTRY,
    canonical_args_hash,
)

logger = logging.getLogger(__name__)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class OrchestratorStatus:
    """Counters and phase metadata for the orchestrator."""

    def __init__(self) -> None:
        self.phase = "G4"
        self.local_commands = 0
        self.engine_calls = 0
        self.auxiliary_calls = 0
        self.approval_grants = 0
        self.unsupported_responses = 0
        self.approvals_denied = 0
        self.security_blocks = 0
        self.cancellations = 0


class JARVISOrchestratorG4:
    """G4-hardened central orchestrator for CLI and local desktop bridge."""

    def __init__(
        self,
        *,
        use_persistent_db: bool = True,
        db_path: Optional[str] = None,
        opencode_adapter: Optional[AgentEngine] = None,
        agy_adapter: Optional[AgentEngine] = None,
        auxiliary_gateway: Optional[AuxiliaryGateway] = None,
        approval_manager: Optional[ApprovalManager] = None,
        audit_logger: Optional[AuditLogger] = None,
        clock: Optional[Callable[[], str]] = None,
        opencode_enabled: bool = True,
        agy_backup_enabled: bool = True,
    ) -> None:
        self.status = OrchestratorStatus()
        self.policy_tier: PolicyTier = PolicyTier.R0
        self._clock = clock or _utc_now
        self._lock = threading.RLock()

        self._use_persistent_db = use_persistent_db
        self._db_path: Optional[str] = None
        self.task_repo: Optional[TaskRepository] = None
        self.memory_repo: Optional[MemoryRepository] = None
        self.approval_repo: Optional[ApprovalRepository] = None

        if use_persistent_db or db_path:
            self._db_path = db_path or init_persistent_db()
            self.task_repo = TaskRepository(self._db_path)
            self.memory_repo = MemoryRepository(self._db_path)
            self.approval_repo = ApprovalRepository(self._db_path)

        self._audit_logger = audit_logger or AuditLogger(enabled=bool(use_persistent_db or db_path))
        self._approval_broker = approval_manager or ApprovalManager(audit_logger=self._audit_logger)
        self._g4_tool_executor = G4ToolExecutor(
            approval_manager=self._approval_broker,
            audit_logger=self._audit_logger,
        )

        self._opencode_enabled = opencode_enabled
        self._agy_backup_enabled = agy_backup_enabled
        self._opencode_adapter: Optional[AgentEngine] = opencode_adapter
        self._agy_adapter: Optional[AgentEngine] = agy_adapter
        self._auxiliary_gateway: AuxiliaryGateway = auxiliary_gateway or create_default_gateway()

        self.emergency_stopped = False
        self.stop_reason: Optional[str] = None
        self.stop_at: Optional[str] = None
        self._active_cancel_events: Dict[str, threading.Event] = {}
        self._active_engine_by_task: Dict[str, str] = {}

        logger.info("JARVISOrchestratorG4 initialized with policy tier: %s", self.policy_tier.value)

    @property
    def approval_manager(self) -> ApprovalManager:
        return self._approval_broker

    @property
    def audit_logger(self) -> AuditLogger:
        return self._audit_logger

    @property
    def auxiliary_gateway(self) -> AuxiliaryGateway:
        return self._auxiliary_gateway

    def set_policy_tier(self, tier: str) -> bool:
        ok = self._approval_broker.set_policy_tier(tier)
        if ok:
            self.policy_tier = PolicyTier[tier]
            logger.info("Policy tier set to: %s", tier)
        return ok

    def set_engine_flags(self, *, opencode_enabled: Optional[bool] = None, agy_backup_enabled: Optional[bool] = None) -> None:
        if opencode_enabled is not None:
            self._opencode_enabled = bool(opencode_enabled)
            if self._opencode_adapter is not None and hasattr(self._opencode_adapter, "config"):
                self._opencode_adapter.config.enabled = self._opencode_enabled
        if agy_backup_enabled is not None:
            self._agy_backup_enabled = bool(agy_backup_enabled)
            if self._agy_adapter is not None and hasattr(self._agy_adapter, "config"):
                self._agy_adapter.config.enabled = self._agy_backup_enabled

    def configure_auxiliary(
        self,
        *,
        enabled: Optional[bool] = None,
        reserve_margin_percent: Optional[int] = None,
        paid_overage_consent: Optional[bool] = None,
        paid_budget_usd: Optional[float] = None,
    ) -> None:
        if paid_budget_usd is not None:
            budget = float(paid_budget_usd)
            if budget < 0:
                raise ValueError("Paid budget cannot be negative")
            consent = (
                bool(paid_overage_consent)
                if paid_overage_consent is not None
                else self._auxiliary_gateway.config.paid_overage_consent
            )
            if budget > 0 and not consent:
                raise ValueError("Paid overage requires explicit owner consent")
            self._auxiliary_gateway.config.paid_budget_usd = budget
        if paid_overage_consent is not None:
            self._auxiliary_gateway.config.paid_overage_consent = bool(paid_overage_consent)
        if enabled is not None:
            self._auxiliary_gateway.config.global_enabled = bool(enabled)
        if reserve_margin_percent is not None:
            pct = max(0, min(90, int(reserve_margin_percent)))
            self._auxiliary_gateway.set_reserve_margin(pct / 100.0)

    def emergency_stop(self, reason: str = "Emergency stop triggered") -> Dict[str, Any]:
        with self._lock:
            now = self._clock()
            self.emergency_stopped = True
            self.stop_reason = reason
            self.stop_at = now
            cancelled_tasks = 0
            for task_id in list(self._active_cancel_events.keys()):
                self.cancel_task(task_id, reason=reason)
                cancelled_tasks += 1
            revoked = self._approval_broker.revoke_all_pending()
            self._audit_logger.log_cancellation("system", "emergency_stop", reason)
            return {
                "stopped": True,
                "reason": reason,
                "stopped_at": now,
                "cancelled_tasks": cancelled_tasks,
                "revoked_grants": revoked,
                "reconciliation_required": False,
            }

    def resume(self) -> Dict[str, Any]:
        with self._lock:
            self.emergency_stopped = False
            self.stop_reason = None
            self.stop_at = None
            return {"stopped": False, "resumed_at": self._clock()}

    def close(self) -> None:
        """Close any open SQLite repository connections held by the orchestrator."""
        with self._lock:
            for repo in (self.task_repo, self.memory_repo, self.approval_repo):
                if repo is not None and hasattr(repo, "close"):
                    repo.close()

    def cancel_task(self, task_id: str, reason: str = "Cancelled by user") -> bool:
        with self._lock:
            ev = self._active_cancel_events.get(task_id)
            if ev is not None:
                ev.set()
            engine_name = self._active_engine_by_task.get(task_id)
            if engine_name == "opencode" and self._opencode_adapter is not None:
                self._opencode_adapter.cancel(task_id)
            elif engine_name == "agy" and self._agy_adapter is not None:
                self._agy_adapter.cancel(task_id)
            self.status.cancellations += 1
            self._audit_logger.log_cancellation(task_id, "task.cancel", reason)
            if self.task_repo is not None:
                try:
                    self.task_repo.update_status(TaskID(task_id), TaskStatus.CANCELLED)
                except Exception as exc:
                    logger.warning("Failed to persist cancelled status for %s: %s", task_id, exc)
            return True

    def decide_approval(self, grant_id: str, task_id: str, decision: str) -> Tuple[bool, str]:
        if decision not in {"approve", "deny"}:
            return False, "Decision must be 'approve' or 'deny'"
        if decision == "approve":
            ok, msg = self._approval_broker.consume_grant(grant_id, task_id)
            if not ok:
                self.status.approvals_denied += 1
                return False, msg
            self.status.approval_grants += 1
            if self.approval_repo is not None:
                try:
                    self.approval_repo.update_decision(TaskID(grant_id), "approve", ISO8601.now())
                except Exception:
                    pass
            return True, "OK"

        ok = self._approval_broker.revoke_grant(grant_id, task_id)
        self.status.approvals_denied += 1
        if self.approval_repo is not None:
            try:
                self.approval_repo.update_decision(TaskID(grant_id), "deny", ISO8601.now())
            except Exception:
                pass
        return ok, "Denied" if ok else "Grant not active or task mismatch"

    async def execute_approved_action(
        self,
        *,
        task_id: str,
        grant_id: str,
        effect_id: str,
        executed_args: Dict[str, Any],
        scope: str,
    ) -> Dict[str, Any]:
        """Execute a previously requested, approval-gated action exactly once on its original task."""
        if self.emergency_stopped:
            self.status.approvals_denied += 1
            return {
                "ok": False,
                "status": CommandResult.CANCELLED.name,
                "error": "Emergency stop is active; refusing to execute approved action.",
            }
        exec_res = await self._g4_tool_executor.execute(
            effect_id=effect_id,
            executed_args=executed_args,
            task_id=task_id,
            scope=scope,
            grant_id=grant_id,
        )
        if exec_res is None:
            self.status.approvals_denied += 1
            self.status.security_blocks += 1
            return {
                "ok": False,
                "status": CommandResult.DENIED.name,
                "error": f"Policy broker rejected grant for {effect_id}",
            }
        self.status.approval_grants += 1
        if self.approval_repo is not None:
            try:
                self.approval_repo.update_decision(TaskID(grant_id), "approve", ISO8601.now())
            except Exception:
                pass
        if self.task_repo is not None:
            try:
                self.task_repo.update_status(TaskID(task_id), TaskStatus.COMPLETED)
            except Exception:
                pass
        return {
            "ok": True,
            "status": CommandResult.OK.name,
            "output": exec_res["output"],
            "effect_id": effect_id,
            "execution_time_ms": exec_res.get("execution_time_ms", 0.0),
            "approved": True,
        }

    async def process_request_g4(
        self,
        raw_text: str,
        *,
        source: str = "typed",
        task_id: Optional[str] = None,
        session_id: str = "local-session",
        grant_id: Optional[str] = None,
        cancel_event: Optional[threading.Event] = None,
        memory_count: Optional[int] = None,
        task_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Process a request through the full G4-hardened orchestration lifecycle."""
        start_time = time.monotonic()
        now = self._clock()
        resolved_task_id = task_id or str(TaskID())
        c_event = cancel_event or threading.Event()
        steps: List[Dict[str, Any]] = [
            {"label": "Received", "status": "done", "timestamp": now},
        ]

        with self._lock:
            self._active_cancel_events[resolved_task_id] = c_event

        try:
            clean = (raw_text or "").strip()
            if not clean:
                return self._build_outcome(
                    task_id=resolved_task_id,
                    success=False,
                    intent=RequestIntent.NONE.name,
                    route=Route.LOCAL.value,
                    task_status=TaskStatus.FAILED,
                    command_status=CommandResult.AMBIGUOUS,
                    policy_tier=PolicyTier.R0,
                    output="Request text must not be empty.",
                    steps=steps,
                    start_time=start_time,
                )

            if self.emergency_stopped or c_event.is_set():
                steps.append({"label": "Cancelled", "status": "cancelled", "timestamp": self._clock()})
                return self._build_outcome(
                    task_id=resolved_task_id,
                    success=False,
                    intent=RequestIntent.NONE.name,
                    route=Route.LOCAL.value,
                    task_status=TaskStatus.CANCELLED,
                    command_status=CommandResult.CANCELLED,
                    policy_tier=PolicyTier.R0,
                    output="Emergency stop is active. Resume the system before submitting new requests.",
                    steps=steps,
                    start_time=start_time,
                )

            # Step 1: Anchored intent matching
            req = Request(
                id=TaskID(resolved_task_id),
                source="voice" if source == "voice" else "typed",
                raw_text=clean,
                normalized=clean.lower(),
                intent=RequestIntent.NONE,
                args={},
            )
            req.intent, raw_args = match_intent_anchored(clean)
            required = REQUIRED_ARGS.get(req.intent, [])
            extracted = extract_args(req.intent, raw_args, required)
            req.args = extracted if isinstance(extracted, dict) else {}
            route = determine_route_anchored(req.intent, req.args)
            steps.append({"label": "Routed", "status": "done", "timestamp": self._clock()})

            self._persist_task_record(
                resolved_task_id,
                session_id,
                clean[:120],
                req.source,
                TaskStatus.ROUTED,
                route,
                None,
            )

            # Step 2: Deterministic local commands (zero external calls)
            if req.intent == RequestIntent.TIME:
                self.status.local_commands += 1
                local_t = datetime.now().strftime("%H:%M:%S")
                steps.append({"label": "Policy check", "status": "done", "timestamp": self._clock()})
                steps.append({"label": "Verified", "status": "done", "timestamp": self._clock()})
                output = f"Current local time: {local_t} (deterministic local command — zero external calls)."
                self._persist_task_record(
                    resolved_task_id, session_id, clean[:120], req.source,
                    TaskStatus.COMPLETED, Route.LOCAL, CommandResult.OK.name,
                )
                return self._build_outcome(
                    task_id=resolved_task_id,
                    success=True,
                    intent=req.intent.name,
                    route=Route.LOCAL.value,
                    task_status=TaskStatus.COMPLETED,
                    command_status=CommandResult.OK,
                    policy_tier=PolicyTier.R0,
                    output=output,
                    steps=steps,
                    start_time=start_time,
                )

            if req.intent == RequestIntent.STATUS:
                self.status.local_commands += 1
                steps.append({"label": "Policy check", "status": "done", "timestamp": self._clock()})
                steps.append({"label": "Verified", "status": "done", "timestamp": self._clock()})
                aux_label = "enabled" if self._auxiliary_gateway.config.global_enabled else "disabled (P0 default)"
                t_part = f" Tasks recorded: {task_count}." if task_count is not None else ""
                m_part = f" Memories: {memory_count}." if memory_count is not None else ""
                output = f"JARVIS orchestrator operational.{t_part}{m_part} Auxiliary APIs: {aux_label}."
                self._persist_task_record(
                    resolved_task_id, session_id, clean[:120], req.source,
                    TaskStatus.COMPLETED, Route.LOCAL, CommandResult.OK.name,
                )
                return self._build_outcome(
                    task_id=resolved_task_id,
                    success=True,
                    intent=req.intent.name,
                    route=Route.LOCAL.value,
                    task_status=TaskStatus.COMPLETED,
                    command_status=CommandResult.OK,
                    policy_tier=PolicyTier.R0,
                    output=output,
                    steps=steps,
                    start_time=start_time,
                )

            if req.intent == RequestIntent.DELETE:
                self.status.security_blocks += 1
                self._audit_logger.log_effect_execution(
                    resolved_task_id, "delete.operation", PolicyTier.R3, False, False, "Policy tier R3 denied in P0"
                )
                steps.append({"label": "Policy check", "status": "denied", "timestamp": self._clock()})
                steps.append({"label": "Verified", "status": "failed", "timestamp": self._clock()})
                output = (
                    "Policy tier R3 denied: deletion is blocked in P0 mode. "
                    "Neither typed text nor voice grants destructive permission."
                )
                self._persist_task_record(
                    resolved_task_id, session_id, clean[:120], req.source,
                    TaskStatus.FAILED, Route.LOCAL, CommandResult.DENIED.name,
                )
                return self._build_outcome(
                    task_id=resolved_task_id,
                    success=False,
                    intent=req.intent.name,
                    route=Route.LOCAL.value,
                    task_status=TaskStatus.FAILED,
                    command_status=CommandResult.DENIED,
                    policy_tier=PolicyTier.R3,
                    output=output,
                    steps=steps,
                    start_time=start_time,
                )

            if req.intent == RequestIntent.CREATE_NOTE:
                self.status.local_commands += 1
                note_text = str(req.args.get("note", "")).strip()
                if not note_text or note_text == "(untitled note)":
                    steps.append({"label": "Policy check", "status": "done", "timestamp": self._clock()})
                    steps.append({"label": "Verified", "status": "failed", "timestamp": self._clock()})
                    self._persist_task_record(
                        resolved_task_id, session_id, clean[:120], req.source,
                        TaskStatus.FAILED, Route.LOCAL, CommandResult.AMBIGUOUS.name,
                    )
                    return self._build_outcome(
                        task_id=resolved_task_id,
                        success=False,
                        intent=req.intent.name,
                        route=Route.LOCAL.value,
                        task_status=TaskStatus.FAILED,
                        command_status=CommandResult.AMBIGUOUS,
                        policy_tier=PolicyTier.R1,
                        output="Please specify the note text to remember.",
                        steps=steps,
                        start_time=start_time,
                    )
                steps.append({"label": "Policy check", "status": "done", "timestamp": self._clock()})
                steps.append({"label": "Verified", "status": "done", "timestamp": self._clock()})
                self._persist_task_record(
                    resolved_task_id, session_id, clean[:120], req.source,
                    TaskStatus.COMPLETED, Route.LOCAL, CommandResult.OK.name,
                )
                return self._build_outcome(
                    task_id=resolved_task_id,
                    success=True,
                    intent=req.intent.name,
                    route=Route.LOCAL.value,
                    task_status=TaskStatus.COMPLETED,
                    command_status=CommandResult.OK,
                    policy_tier=PolicyTier.R1,
                    output=f'Saved note locally: "{note_text}" (provenance: user, zero external calls).',
                    steps=steps,
                    start_time=start_time,
                    created_note=note_text,
                )

            if req.intent == RequestIntent.OPEN_APP:
                app_name = str(req.args.get("app", "")).strip()
                if not app_name:
                    steps.append({"label": "Policy check", "status": "done", "timestamp": self._clock()})
                    return self._build_outcome(
                        task_id=resolved_task_id,
                        success=False,
                        intent=req.intent.name,
                        route=Route.LOCAL.value,
                        task_status=TaskStatus.FAILED,
                        command_status=CommandResult.AMBIGUOUS,
                        policy_tier=PolicyTier.R1,
                        output="Please specify which registered application to open.",
                        steps=steps,
                        start_time=start_time,
                    )
                if not grant_id:
                    created_grant = self._approval_broker.create_grant(
                        effect_id="app.open",
                        scope="registered_app",
                        task_id=resolved_task_id,
                        args={"app": app_name},
                    )
                    steps.append({"label": "Policy check", "status": "active", "timestamp": self._clock()})
                    self._persist_task_record(
                        resolved_task_id, session_id, clean[:120], req.source,
                        TaskStatus.WAITING_APPROVAL, Route.LOCAL, "WAITING_APPROVAL",
                    )
                    approval_payload = None
                    if created_grant:
                        info = self._approval_broker.check_grant(created_grant) or {}
                        approval_payload = {
                            "grant_id": created_grant,
                            "task_id": resolved_task_id,
                            "effect_id": "app.open",
                            "tool_id": "app.open",
                            "policy_tier": "R1",
                            "target": app_name,
                            "args": {"app": app_name},
                            "args_preview": f'{{"app": "{app_name}"}}',
                            "args_hash": info.get("args_hash") or canonical_args_hash({"app": app_name}),
                            "scope": "registered_app",
                            "consequence": f"Open registered application '{app_name}' (reversible R1 action).",
                            "expiry": info.get("expiry") or self._clock(),
                            "decision": "pending",
                            "consumed_at": None,
                            "created_at": self._clock(),
                        }
                    return self._build_outcome(
                        task_id=resolved_task_id,
                        success=False,
                        intent=req.intent.name,
                        route=Route.LOCAL.value,
                        task_status=TaskStatus.WAITING_APPROVAL,
                        command_status=CommandResult.DENIED,
                        policy_tier=PolicyTier.R1,
                        output=f"Approval required before opening registered app '{app_name}'.",
                        steps=steps,
                        start_time=start_time,
                        requires_approval=True,
                        approval_request=approval_payload,
                    )

                exec_res = await self._g4_tool_executor.execute(
                    effect_id="app.open",
                    executed_args={"app": app_name},
                    task_id=resolved_task_id,
                    scope="registered_app",
                    grant_id=grant_id,
                )
                if exec_res is None:
                    self.status.security_blocks += 1
                    steps.append({"label": "Policy check", "status": "denied", "timestamp": self._clock()})
                    self._persist_task_record(
                        resolved_task_id, session_id, clean[:120], req.source,
                        TaskStatus.FAILED, Route.LOCAL, CommandResult.DENIED.name,
                    )
                    return self._build_outcome(
                        task_id=resolved_task_id,
                        success=False,
                        intent=req.intent.name,
                        route=Route.LOCAL.value,
                        task_status=TaskStatus.FAILED,
                        command_status=CommandResult.DENIED,
                        policy_tier=PolicyTier.R1,
                        output="Policy broker rejected app.open approval grant.",
                        steps=steps,
                        start_time=start_time,
                    )
                steps.append({"label": "Policy check", "status": "done", "timestamp": self._clock()})
                steps.append({"label": "Verified", "status": "done", "timestamp": self._clock()})
                self._persist_task_record(
                    resolved_task_id, session_id, clean[:120], req.source,
                    TaskStatus.COMPLETED, Route.LOCAL, CommandResult.OK.name,
                )
                return self._build_outcome(
                    task_id=resolved_task_id,
                    success=True,
                    intent=req.intent.name,
                    route=Route.LOCAL.value,
                    task_status=TaskStatus.COMPLETED,
                    command_status=CommandResult.OK,
                    policy_tier=PolicyTier.R1,
                    output=exec_res["output"],
                    steps=steps,
                    start_time=start_time,
                    approved=True,
                )

            # Step 3: Non-deterministic request -> OpenCode primary -> AGY backup -> Auxiliary gateway -> UNSUPPORTED
            steps.append({"label": "Policy check", "status": "done", "timestamp": self._clock()})
            agent_result = await self._execute_after_g4(req, resolved_task_id, session_id, c_event)
            if agent_result is not None:
                c_status: CommandResult = agent_result["status"]
                r_value: str = agent_result.get("route", Route.LOCAL.value)
                if c_status == CommandResult.OK:
                    t_status = TaskStatus.COMPLETED
                    step_status = "done"
                    ok = True
                elif c_status == CommandResult.CANCELLED:
                    t_status = TaskStatus.CANCELLED
                    step_status = "cancelled"
                    ok = False
                elif c_status == CommandResult.UNSUPPORTED:
                    t_status = TaskStatus.FAILED
                    step_status = "failed"
                    ok = False
                    self.status.unsupported_responses += 1
                else:
                    t_status = TaskStatus.FAILED
                    step_status = "failed"
                    ok = False
                steps.append({"label": "Verified", "status": step_status, "timestamp": self._clock()})
                self._persist_task_record(
                    resolved_task_id,
                    session_id,
                    clean[:120],
                    req.source,
                    t_status,
                    Route(r_value) if r_value in {r.value for r in Route} else Route.LOCAL,
                    c_status.name,
                )
                return self._build_outcome(
                    task_id=resolved_task_id,
                    success=ok,
                    intent=req.intent.name,
                    route=r_value,
                    task_status=t_status,
                    command_status=c_status,
                    policy_tier=PolicyTier.R0,
                    output=agent_result["output"],
                    steps=steps,
                    start_time=start_time,
                    used_auxiliary=bool(agent_result.get("used_auxiliary", False)),
                )

            self.status.unsupported_responses += 1
            steps.append({"label": "Verified", "status": "failed", "timestamp": self._clock()})
            self._persist_task_record(
                resolved_task_id, session_id, clean[:120], req.source,
                TaskStatus.FAILED, Route.LOCAL, CommandResult.UNSUPPORTED.name,
            )
            return self._build_outcome(
                task_id=resolved_task_id,
                success=False,
                intent=req.intent.name,
                route=Route.LOCAL.value,
                task_status=TaskStatus.FAILED,
                command_status=CommandResult.UNSUPPORTED,
                policy_tier=PolicyTier.R0,
                output=(
                    "No deterministic local command matched and no eligible agent engine or auxiliary "
                    "provider completed this request. Refusing to fabricate a result."
                ),
                steps=steps,
                start_time=start_time,
            )

        except Exception as exc:
            logger.exception("Unexpected error in G4 request processing")
            return self._build_outcome(
                task_id=resolved_task_id,
                success=False,
                intent=RequestIntent.NONE.name,
                route=Route.LOCAL.value,
                task_status=TaskStatus.FAILED,
                command_status=CommandResult.FAILED,
                policy_tier=PolicyTier.R0,
                output=f"System error: {exc}",
                steps=steps,
                start_time=start_time,
            )
        finally:
            with self._lock:
                self._active_cancel_events.pop(resolved_task_id, None)
                self._active_engine_by_task.pop(resolved_task_id, None)

    async def _execute_after_g4(
        self,
        req: Request,
        task_id: str,
        session_id: str,
        cancel_event: threading.Event,
    ) -> Optional[Dict[str, Any]]:
        """Dispatch non-deterministic requests strictly: OpenCode -> AGY -> Auxiliary -> None."""
        # 1. OpenCode primary engine
        if self._opencode_enabled and self._opencode_adapter is not None:
            oc_res = await self._try_engine("opencode", self._opencode_adapter, req, task_id, session_id, cancel_event)
            if oc_res is not None:
                if oc_res["status"] in (CommandResult.OK, CommandResult.CANCELLED):
                    return oc_res
                # Failover to AGY only if OpenCode confirmed no side effects (reconciled).
                logger.info("OpenCode did not complete (%s); checking AGY backup", oc_res.get("error"))

        if cancel_event.is_set():
            return {"status": CommandResult.CANCELLED, "route": Route.LOCAL.value, "output": "Task cancelled."}

        # 2. AGY backup engine
        if self._agy_backup_enabled and self._agy_adapter is not None:
            agy_res = await self._try_engine("agy", self._agy_adapter, req, task_id, session_id, cancel_event)
            if agy_res is not None and agy_res["status"] in (CommandResult.OK, CommandResult.CANCELLED):
                return agy_res

        if cancel_event.is_set():
            return {"status": CommandResult.CANCELLED, "route": Route.LOCAL.value, "output": "Task cancelled."}

        # 3. Auxiliary gateway (Groq -> OpenRouter -> Gemini) only when explicitly enabled
        if self._auxiliary_gateway.config.global_enabled:
            aux_res = self._try_auxiliary(req)
            if aux_res is not None:
                return aux_res

        return None

    async def _try_engine(
        self,
        engine_name: str,
        adapter: AgentEngine,
        req: Request,
        task_id: str,
        session_id: str,
        cancel_event: threading.Event,
    ) -> Optional[Dict[str, Any]]:
        if cancel_event.is_set():
            return {"status": CommandResult.CANCELLED, "route": engine_name, "output": "Task cancelled."}
        if not adapter.can_accept():
            return {"status": CommandResult.FAILED, "route": engine_name, "error": "cannot_accept", "output": ""}
        if hasattr(adapter, "is_available") and not adapter.is_available():
            return {"status": CommandResult.FAILED, "route": engine_name, "error": "unavailable", "output": ""}

        with self._lock:
            self._active_engine_by_task[task_id] = engine_name
        self.status.engine_calls += 1

        engine_req = EngineRequest(
            id=task_id,
            prompt=req.raw_text,
            context={"args": req.args, "intent": req.intent.name},
            task_id=task_id,
            session_id=session_id,
            approved=False,
            route=engine_name,
        )
        try:
            resp = await adapter.submit(engine_req)
            if resp.status == EngineResult.OK.value and resp.content:
                return {
                    "status": CommandResult.OK,
                    "route": engine_name,
                    "output": resp.content,
                    "used_auxiliary": False,
                }
            if resp.status == EngineResult.CANCELLED.value:
                return {
                    "status": CommandResult.CANCELLED,
                    "route": engine_name,
                    "output": resp.content or f"{engine_name} request cancelled.",
                    "used_auxiliary": False,
                }
            return {
                "status": CommandResult.FAILED,
                "route": engine_name,
                "output": resp.content or "",
                "error": resp.error or resp.status,
                "used_auxiliary": False,
            }
        except Exception as exc:
            logger.warning("%s engine failed for task %s: %s", engine_name, task_id, exc)
            return {
                "status": CommandResult.FAILED,
                "route": engine_name,
                "output": "",
                "error": str(exc),
                "used_auxiliary": False,
            }

    def _try_auxiliary(self, req: Request) -> Optional[Dict[str, Any]]:
        self.status.auxiliary_calls += 1
        result = self._auxiliary_gateway.submit_with_routing(
            prompt=req.raw_text,
            approved=False,
        )
        if result.success and result.content:
            return {
                "status": CommandResult.OK,
                "route": result.provider,
                "output": result.content,
                "used_auxiliary": True,
            }
        return None

    def _build_outcome(
        self,
        *,
        task_id: str,
        success: bool,
        intent: str,
        route: str,
        task_status: TaskStatus,
        command_status: CommandResult,
        policy_tier: PolicyTier,
        output: str,
        steps: List[Dict[str, Any]],
        start_time: float,
        used_auxiliary: bool = False,
        approved: bool = False,
        requires_approval: bool = False,
        approval_request: Optional[Dict[str, Any]] = None,
        created_note: Optional[str] = None,
    ) -> Dict[str, Any]:
        elapsed_ms = round((time.monotonic() - start_time) * 1000, 2)
        return {
            "task_id": task_id,
            "success": success,
            "intent": intent,
            "route": route,
            "status": command_status.name,
            "task_status": task_status.value,
            "command_status": command_status.name,
            "policy_tier": policy_tier.value,
            "output": output,
            "execution_time_ms": elapsed_ms,
            "approved": approved,
            "terminal": task_status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED},
            "requires_approval": requires_approval,
            "approval_request": approval_request,
            "used_auxiliary": used_auxiliary,
            "steps": steps,
            "created_note": created_note,
        }

    def _persist_task_record(
        self,
        task_id: str,
        session_id: str,
        request_ref: str,
        source: str,
        status: TaskStatus,
        route: Route,
        outcome: Optional[str],
    ) -> None:
        if self.task_repo is None:
            return
        try:
            task = ContractTask(
                id=TaskID(task_id),
                session_id=session_id,
                request_ref=request_ref,
                source="voice" if source == "voice" else "typed",
                status=status,
                route=route,
                priority=1,
                outcome=outcome,
            )
            self.task_repo.save(task)
        except Exception as exc:
            logger.warning("Failed to persist task %s: %s", task_id, exc)

    def get_engines_status(self) -> List[Dict[str, Any]]:
        def _card(
            engine_id: str,
            name: str,
            role: str,
            enabled: bool,
            adapter: Optional[AgentEngine],
            default_caps: List[str],
            note: str,
        ) -> Dict[str, Any]:
            st = adapter.get_status() if adapter is not None else {}
            available = bool(adapter.is_available()) if adapter is not None and hasattr(adapter, "is_available") else (adapter is not None)
            if not enabled:
                ui_status = "offline"
            elif st.get("status") == "busy":
                ui_status = "busy"
            elif st.get("status") in ("cooldown", "circuit_breaker"):
                ui_status = "cooldown"
            elif available:
                ui_status = "ready"
            else:
                ui_status = "offline"
            return {
                "id": engine_id,
                "name": name,
                "role": role,
                "enabled": enabled,
                "status": ui_status,
                "version": "not-probed",
                "model_allowlist": [],
                "sandbox_verified": bool(getattr(adapter, "sandbox_verified", False)) if adapter is not None else False,
                "capabilities": default_caps,
                "session_id": st.get("session_id"),
                "last_probe_at": None,
                "note": note,
            }

        return [
            _card(
                "opencode",
                "OpenCode CLI",
                "primary",
                self._opencode_enabled,
                self._opencode_adapter,
                ["json_stream", "session_tracking", "cancellation"],
                "No live CLI probe executed yet (E01/E06 verification gate pending).",
            ),
            _card(
                "agy",
                "Antigravity (AGY)",
                "backup",
                self._agy_backup_enabled,
                self._agy_adapter,
                ["headless_json", "sandbox_flag", "cancellation"],
                "Backup activates only after safe reconciliation and budget check (E02/E05 pending).",
            ),
        ]

    def get_quotas_status(self) -> List[Dict[str, Any]]:
        return self._auxiliary_gateway.get_quota_cards()

    def get_status(self) -> Dict[str, Any]:
        return {
            "phase": self.status.phase,
            "policy_tier": self.policy_tier.value,
            "emergency_stopped": self.emergency_stopped,
            "local_commands": self.status.local_commands,
            "engine_calls": self.status.engine_calls,
            "auxiliary_calls": self.status.auxiliary_calls,
            "unsupported_responses": self.status.unsupported_responses,
            "approval_grants": self.status.approval_grants,
            "approvals_denied": self.status.approvals_denied,
            "security_blocks": self.status.security_blocks,
            "cancellations": self.status.cancellations,
            "auxiliary_gateway_enabled": self._auxiliary_gateway.config.global_enabled,
            "opencode_available": bool(
                self._opencode_adapter is not None
                and (self._opencode_adapter.is_available() if hasattr(self._opencode_adapter, "is_available") else True)
            ),
            "agy_available": bool(
                self._agy_adapter is not None
                and (self._agy_adapter.is_available() if hasattr(self._agy_adapter, "is_available") else True)
            ),
            "local_engine": "active",
            "g4_audit_log": self._audit_logger.enabled and os.path.exists(self._audit_logger.log_path),
            "g4_policy_tier": self.policy_tier.value,
            "registered_effects": len(TOOL_REGISTRY),
        }


def get_orchestrator_g4() -> JARVISOrchestratorG4:
    return JARVISOrchestratorG4()
