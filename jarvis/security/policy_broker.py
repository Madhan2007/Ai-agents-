"""Policy broker for JARVIS G4 security enforcement.

Enforces deny-by-default policy tiers R0-R3 with exact action and argument
binding, replay protection, and durable effect receipts.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from jarvis.domain.contracts import (
    ApprovalGrant,
    ISO8601 as ISO8601_,
    PolicyTier,
    TaskID,
)

logger = logging.getLogger(__name__)


class RiskLevel(Enum):
    MINIMAL = "minimal"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


EFFECT_ID_REGEX = re.compile(r"^[a-z_][a-z0-9_.]{0,31}$")

ALLOWED_EFFECTS: Dict[str, Dict[str, Any]] = {
    "time.read": {"tier": PolicyTier.R0, "scope": "local"},
    "status.read": {"tier": PolicyTier.R0, "scope": "local"},
    "notes.read": {"tier": PolicyTier.R0, "scope": "local"},
    "prefs.read": {"tier": PolicyTier.R0, "scope": "local"},
    "app.open": {"tier": PolicyTier.R1, "scope": "registered_app"},
    "note.create": {"tier": PolicyTier.R1, "scope": "user_note"},
    "pref.set": {"tier": PolicyTier.R1, "scope": "user_preference"},
    "app.launch": {"tier": PolicyTier.R2, "scope": "registered_app"},
    "file.read": {"tier": PolicyTier.R2, "scope": "user_file"},
}

TOOL_REGISTRY: Dict[str, Dict[str, Any]] = {}


def canonical_args_hash(args: Dict[str, Any]) -> str:
    encoded = json.dumps(args or {}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def register_tool(
    effect_id: str,
    tier: PolicyTier,
    scope: str,
    validator=None,
    executor=None,
) -> None:
    if not EFFECT_ID_REGEX.match(effect_id):
        raise ValueError(f"Invalid effect_id: {effect_id}")
    TOOL_REGISTRY[effect_id] = {
        "tier": tier,
        "scope": scope,
        "validator": validator,
        "executor": executor,
        "registered_at": time.time(),
    }
    logger.info("Tool registered: %s (tier=%s, scope=%s)", effect_id, tier.value, scope)


risk_classification: Dict[str, str] = {
    "time.read": "minimal",
    "status.read": "minimal",
    "notes.read": "minimal",
    "prefs.read": "minimal",
    "app.open": "low",
    "note.create": "low",
    "pref.set": "low",
    "app.launch": "medium",
    "file.read": "medium",
}


def safe_path(base_dir: str, target_path: str) -> Optional[str]:
    if not base_dir or not target_path:
        return None
    base_resolved = os.path.realpath(base_dir)
    target_resolved = os.path.realpath(os.path.join(base_dir, target_path))
    if not target_resolved.startswith(base_resolved + os.sep) and target_resolved != base_resolved:
        return None
    if os.path.commonpath([base_resolved, target_resolved]) != base_resolved:
        return None
    return target_resolved


class AuditLogger:
    def __init__(self, log_path: Optional[str] = None, enabled: bool = True):
        self.enabled = enabled
        self.log_path = log_path or os.path.expanduser("~/.jarvis/audit.log")
        if self.enabled:
            parent = os.path.dirname(self.log_path)
            if parent:
                os.makedirs(parent, exist_ok=True)

    def log_approval(self, grant_id, task_id, effect_id, tier, decision, approved):
        entry = {
            "timestamp": time.time(),
            "event": "approval",
            "grant_id": str(grant_id),
            "task_id": str(task_id),
            "effect_id": effect_id,
            "policy_tier": tier.value if hasattr(tier, "value") else str(tier),
            "decision": decision,
            "approved": bool(approved),
        }
        self._append(entry)

    def log_effect_execution(self, task_id, effect_id, tier, approved, success, output=""):
        entry = {
            "timestamp": time.time(),
            "event": "effect_execution",
            "task_id": str(task_id),
            "effect_id": effect_id,
            "policy_tier": tier.value if hasattr(tier, "value") else str(tier),
            "approved": bool(approved),
            "success": bool(success),
            "output": str(output)[:200],
        }
        self._append(entry)

    def log_cancellation(self, task_id, effect_id, reason):
        entry = {
            "timestamp": time.time(),
            "event": "cancellation",
            "task_id": str(task_id),
            "effect_id": effect_id,
            "reason": str(reason)[:200],
        }
        self._append(entry)

    def _append(self, entry: Dict[str, Any]) -> None:
        if not self.enabled:
            return
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, sort_keys=True) + "\n")
        except Exception as exc:
            logger.error("Failed audit write: %s", exc)


class ApprovalManager:
    def __init__(self, audit_logger: Optional[AuditLogger] = None):
        self.tier = PolicyTier.R0
        self._grants: Dict[str, ApprovalGrant] = {}
        self._next_grant_id = 1
        self.audit_logger = audit_logger or AuditLogger()
        self._consumed: set[str] = set()

    def set_policy_tier(self, tier_str: str) -> bool:
        try:
            candidate = PolicyTier[tier_str]
            if candidate == PolicyTier.UNKNOWN:
                return False
            self.tier = candidate
            return True
        except KeyError:
            return False

    def effect_tier(self, effect_id: str) -> PolicyTier:
        if effect_id in TOOL_REGISTRY:
            return TOOL_REGISTRY[effect_id]["tier"]
        if effect_id in ALLOWED_EFFECTS:
            return ALLOWED_EFFECTS[effect_id]["tier"]
        return PolicyTier.R3  # unknown effects fail closed as R3

    def needs_approval(self, effect_id: str) -> bool:
        eff_tier = self.effect_tier(effect_id)
        if eff_tier == PolicyTier.R0:
            return False
        return True

    def create_grant(
        self,
        effect_id: str,
        scope: str,
        task_id: str,
        args: Optional[Dict[str, Any]] = None,
        expiry_iso: Optional[str] = None,
        grant_id: Optional[str] = None,
    ) -> Optional[str]:
        if effect_id not in ALLOWED_EFFECTS:
            return None
        effect_info = ALLOWED_EFFECTS[effect_id]
        if effect_info["scope"] != scope:
            return None
        if effect_info["tier"] == PolicyTier.R3:
            return None

        if expiry_iso:
            try:
                datetime.fromisoformat(expiry_iso)
                expires_at = ISO8601_(expiry_iso)
            except ValueError:
                return None
        else:
            expires_at = ISO8601_(
                (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
            )

        resolved_id = grant_id or f"grant-{self._next_grant_id}"
        self._next_grant_id += 1
        grant = ApprovalGrant(
            grant_id=TaskID(resolved_id),
            task_id=TaskID(str(task_id)),
            effect_id=effect_id,
            args_hash=canonical_args_hash(args or {}),
            scope=scope,
            expiry=expires_at,
            decision="pending",
        )
        self._grants[resolved_id] = grant
        logger.info("Created grant: %s (effect=%s, scope=%s)", resolved_id, effect_id, scope)
        self.audit_logger.log_approval(resolved_id, task_id, effect_id, effect_info["tier"], "pending", False)
        return resolved_id

    def consume_grant(
        self,
        grant_id: str,
        task_id: str,
        effect_id: Optional[str] = None,
        executed_args: Optional[Dict[str, Any]] = None,
        scope: Optional[str] = None,
    ) -> Tuple[bool, str]:
        grant = self._grants.get(grant_id)
        if not grant:
            self.audit_logger.log_approval(grant_id, task_id, effect_id or "unknown", self.tier, "not_found", False)
            return False, "Grant not found"
        if grant.is_expired():
            self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.tier, "expired", False)
            return False, "Grant expired"
        if grant.is_consumed() or grant_id in self._consumed:
            self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.tier, "replayed", False)
            self._consumed.add(grant_id)
            return False, "Grant already consumed (replay prevented)"
        if grant.task_id != TaskID(str(task_id)):
            self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.tier, "task_mismatch", False)
            return False, "Grant task_id mismatch: grant bound to different task"
        if effect_id is not None and grant.effect_id != effect_id:
            self.audit_logger.log_approval(grant_id, task_id, effect_id, self.tier, "effect_mismatch", False)
            return False, "Grant effect_id mismatch"
        if scope is not None and grant.scope != scope:
            self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.tier, "scope_mismatch", False)
            return False, "Grant scope mismatch"
        if executed_args is not None:
            actual_hash = canonical_args_hash(executed_args)
            if grant.args_hash and grant.args_hash != actual_hash:
                self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.tier, "args_mismatch", False)
                return False, "Grant arguments hash mismatch"
        if self.effect_tier(grant.effect_id) == PolicyTier.R3:
            self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, PolicyTier.R3, "r3_denied", False)
            return False, "Policy tier R3 actions cannot be approved in P0"

        grant.decision = "approve"
        grant.consumed_at = ISO8601_.now()
        self._consumed.add(grant_id)
        logger.info("Consumed grant: %s for task %s", grant_id, task_id)
        self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.effect_tier(grant.effect_id), "approve", True)
        return True, "OK"

    def check_grant(self, grant_id: str) -> Optional[Dict[str, Any]]:
        grant = self._grants.get(grant_id)
        if not grant:
            return None
        if grant.is_expired():
            return {
                "status": "expired",
                "grant_id": grant_id,
                "effect_id": grant.effect_id,
                "decision": grant.decision,
            }
        if grant.is_consumed():
            return {
                "status": "consumed",
                "grant_id": grant_id,
                "effect_id": grant.effect_id,
                "decision": grant.decision,
            }
        return {
            "status": "active",
            "grant_id": grant_id,
            "task_id": str(grant.task_id),
            "effect_id": grant.effect_id,
            "scope": grant.scope,
            "args_hash": grant.args_hash,
            "expiry": str(grant.expiry),
            "decision": grant.decision,
            "is_consumed": grant.is_consumed(),
            "is_expired": grant.is_expired(),
        }

    def revoke_grant(self, grant_id: str, task_id: str) -> bool:
        grant = self._grants.get(grant_id)
        if not grant or grant.is_consumed() or grant.is_expired():
            return False
        if task_id and grant.task_id != TaskID(str(task_id)):
            return False
        grant.decision = "deny"
        grant.consumed_at = ISO8601_.now()
        self._consumed.add(grant_id)
        self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.effect_tier(grant.effect_id), "deny", False)
        return True

    def revoke_all_pending(self) -> int:
        count = 0
        for gid, grant in list(self._grants.items()):
            if not grant.is_consumed() and not grant.is_expired():
                grant.decision = "deny"
                grant.consumed_at = ISO8601_.now()
                self._consumed.add(gid)
                self.audit_logger.log_approval(
                    gid, str(grant.task_id), grant.effect_id, self.effect_tier(grant.effect_id), "revoked_stop", False
                )
                count += 1
        return count


class EffectVerifier:
    @staticmethod
    def verify(effect_id: str, granted_args: Optional[Dict[str, Any]], executed_args: Dict[str, Any], scope: str) -> Tuple[bool, str]:
        if effect_id not in ALLOWED_EFFECTS:
            return False, "Unknown effect"
        effect_info = ALLOWED_EFFECTS[effect_id]
        if effect_info["scope"] != scope:
            return False, f"Scope mismatch: {scope} vs {effect_info['scope']}"
        if granted_args is not None and granted_args != executed_args:
            return False, "Args mismatch"
        return True, "OK"


class G4ToolExecutor:
    def __init__(self, approval_manager: ApprovalManager, audit_logger: AuditLogger):
        self.approval_manager = approval_manager
        self.audit_logger = audit_logger

    async def execute(
        self,
        effect_id: str,
        executed_args: Dict[str, Any],
        task_id: str,
        scope: str,
        grant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        start = time.time()

        # Step 1: Verify effect exists and scope matches
        verifier_ok, verifier_msg = EffectVerifier.verify(effect_id, None, executed_args, scope)
        if not verifier_ok:
            self._block(effect_id, "verification_failed", verifier_msg, task_id, scope)
            return None

        # Step 2: Registry lookup
        if effect_id not in TOOL_REGISTRY:
            self._block(effect_id, "effect_not_registered", "Not in registry", task_id, scope)
            return None
        tool_info = TOOL_REGISTRY[effect_id]
        effect_tier: PolicyTier = tool_info["tier"]
        effect_scope: str = tool_info["scope"]

        if effect_scope != scope:
            self._block(effect_id, "scope_mismatch", f"Scope {effect_scope} vs {scope}", task_id, scope)
            return None

        # Step 3: Policy tier enforcement (R3 always denied in P0 except R0 reads)
        if effect_tier == PolicyTier.R3:
            self._block(effect_id, "r3_denied", f"P0 denied: {effect_id}", task_id, scope)
            return None
        if self.approval_manager.tier == PolicyTier.R3 and effect_tier != PolicyTier.R0:
            self._block(effect_id, "r3_denied", f"P0 policy tier R3 blocks: {effect_id}", task_id, scope)
            return None

        # Step 4: Grant consumption for approval-gated effects
        grant_consumed = False
        if self.approval_manager.needs_approval(effect_id):
            if not grant_id:
                self._block(effect_id, "approval_required", "Explicit grant_id required", task_id, scope)
                return None
            ok, msg = self.approval_manager.consume_grant(
                grant_id=grant_id,
                task_id=task_id,
                effect_id=effect_id,
                executed_args=executed_args,
                scope=scope,
            )
            if not ok:
                self._block(effect_id, "grant_consumption_failed", msg, task_id, scope)
                return None
            grant_consumed = True

        # Step 5: Argument validation
        validator = tool_info.get("validator")
        if validator:
            try:
                ok, msg, validated = validator(executed_args)
                if not ok:
                    self._block(effect_id, "arg_validation_failed", msg, task_id, scope)
                    return None
                executed_args = validated
            except Exception as exc:
                self._block(effect_id, "arg_validation_error", str(exc)[:200], task_id, scope)
                return None

        # Step 6: Risk check
        risk = risk_classification.get(effect_id, "medium")
        if risk == "high":
            self._block(effect_id, "too_risky", f"Risk {risk}: {effect_id}", task_id, scope)
            return None

        # Step 7: Execute
        executor = tool_info.get("executor")
        if not executor:
            self._block(effect_id, "no_executor", "No executor", task_id, scope)
            return None
        try:
            if asyncio.iscoroutinefunction(executor):
                result = await executor(executed_args)
            else:
                loop = asyncio.get_running_loop()
                result = await loop.run_in_executor(None, executor, executed_args)
        except Exception as exc:
            self._block(effect_id, "executor_exception", str(exc)[:200], task_id, scope)
            return None

        # Step 8: Log success
        elapsed = (time.time() - start) * 1000
        output = str(result)[:200] if result else ""
        self.audit_logger.log_effect_execution(
            task_id, effect_id, self.approval_manager.tier, grant_consumed, True, output
        )
        return {
            "status": "ok",
            "output": output,
            "execution_time_ms": round(elapsed, 2),
            "approved": grant_consumed,
            "terminal": True,
            "effect_id": effect_id,
            "risk_level": risk,
        }

    def _block(self, effect_id, reason, detail, task_id, scope):
        self.audit_logger.log_effect_execution(
            task_id, effect_id, self.approval_manager.tier, False, False, f"BLOCKED: {reason} | {detail}"
        )
        logger.warning(
            "G4 BLOCK: effect=%s reason=%s detail=%s task=%s scope=%s",
            effect_id, reason, detail, task_id, scope,
        )
        return None


# Register R0 effects
register_tool("time.read", PolicyTier.R0, "local")
register_tool("status.read", PolicyTier.R0, "local")
register_tool("notes.read", PolicyTier.R0, "local")
register_tool("prefs.read", PolicyTier.R0, "local")

# Register R1 effects (require approval grant bound to task/effect/scope/args)
register_tool(
    "app.open",
    PolicyTier.R1,
    "registered_app",
    executor=lambda a: f"Opening registered app: {a.get('app', 'unknown')} (verified)",
)
register_tool(
    "note.create",
    PolicyTier.R1,
    "user_note",
    executor=lambda a: f"Note saved locally: '{a.get('note', '')}'",
)
register_tool(
    "pref.set",
    PolicyTier.R1,
    "user_preference",
    executor=lambda a: f"Preference saved: '{a.get('key', '')}'='{a.get('value', '')}'",
)
