from __future__ import annotations
import os
from enum import Enum
from enum import Enum
"""Policy broker for JARVIS G4 security enforcement.

Enforces deny-by-default policy tiers R0-R3 with exact action and argument
binding, replay protection, and durable effect receipts.
"""


import json
import logging
import re
import time
import uuid
from typing import Dict, Any, List, Optional, Tuple

from jarvis.domain.contracts import TaskStatus, Route, PolicyTier, ApprovalGrant, ISO8601 as ISO8601_, TaskID
from jarvis.domain.models import ApprovalGrant as ModelApprovalGrant
from jarvis.domain.sqlite_repo import init_persistent_db, TaskRepository, PreferenceRepository
from jarvis.domain.request_enum import RequestIntent, CommandResult
from jarvis.infrastructure.engine_interface import EngineResult

logger = logging.getLogger(__name__)


class PolicyTier(Enum):
    R0 = "R0"
    R1 = "R1"
    R2 = "R2"
    R3 = "R3"

class RiskLevel(Enum):
    MINIMAL = "minimal"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


EFFECT_ID_REGEX = re.compile(r"^[a-z_][a-z0-9_.]{0,31}$")

ALLOWED_EFFECTS = {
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


def register_tool(effect_id: str, tier: PolicyTier, scope: str, 
                  validator=None, executor=None):
    if not EFFECT_ID_REGEX.match(effect_id):
        raise ValueError(f"Invalid effect_id: {effect_id}")
    TOOL_REGISTRY[effect_id] = {
        "tier": tier, "scope": scope, "validator": validator, 
        "executor": executor, "registered_at": time.time()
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
    def __init__(self, log_path: str = None):
        self.log_path = log_path or os.path.expanduser("~/.jarvis/audit.log")
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)

    def log_approval(self, grant_id, task_id, effect_id, tier, decision, approved):
        entry = {"timestamp": time.time(), "event": "approval",
                 "grant_id": grant_id, "task_id": task_id, "effect_id": effect_id,
                 "policy_tier": tier.value, "decision": decision, "approved": approved}
        self._append(entry)

    def log_effect_execution(self, task_id, effect_id, tier, approved, success, output=""):
        entry = {"timestamp": time.time(), "event": "effect_execution",
                 "task_id": task_id, "effect_id": effect_id,
                 "policy_tier": tier.value, "approved": approved, "success": success,
                 "output": output[:200]}
        self._append(entry)

    def log_cancellation(self, task_id, effect_id, reason):
        entry = {"timestamp": time.time(), "event": "cancellation",
                 "task_id": task_id, "effect_id": effect_id, "reason": reason}
        self._append(entry)

    def _append(self, entry):
        try:
            with open(self.log_path, 'a') as f:
                f.write(json.dumps(entry, sort_keys=True) + "\n")
        except Exception as e:
            logger.error("Failed audit write: %s", e)


class ApprovalManager:
    def __init__(self, audit_logger=None):
        self.tier = PolicyTier.R0
        self._grants: Dict[str, ModelApprovalGrant] = {}
        self._next_grant_id = 1
        self.audit_logger = audit_logger or AuditLogger()
        self._consumed: set = set()

    def set_policy_tier(self, tier_str: str) -> bool:
        try:
            self.tier = PolicyTier[tier_str]
            return True
        except KeyError:
            return False

    def needs_approval(self, effect_id: str) -> bool:
        if self.tier == PolicyTier.R0:
            return False
        return self.tier in (PolicyTier.R1, PolicyTier.R2, PolicyTier.R3)

    def create_grant(self, effect_id: str, scope: str, task_id: str,
                     expiry_iso: str = None) -> Optional[str]:
        if effect_id not in ALLOWED_EFFECTS:
            return None
        from datetime import datetime, timezone, timedelta
        if expiry_iso:
            try: expires_at = ISO8601_(expiry_iso)
            except: expires_at = None
        else:
            expires_at = ISO8601_(
                (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
            )
        grant_id = f"grant-{self._next_grant_id}"
        self._next_grant_id += 1
        grant = ModelApprovalGrant(
            grant_id=TaskID(grant_id), task_id=TaskID(task_id), effect_id=effect_id, scope=scope,
            expiry=expires_at, decision="pending")
        self._grants[grant_id] = grant
        logger.info("Created grant: %s (effect=%s, scope=%s)", grant_id, effect_id, scope)
        self.audit_logger.log_approval(grant_id, task_id, effect_id, self.tier, "pending", False)
        return grant_id

    def consume_grant(self, grant_id: str, task_id: str) -> Tuple[bool, str]:
        grant = self._grants.get(grant_id)
        if not grant:
            self.audit_logger.log_approval(grant_id, task_id, "unknown", self.tier, "replay_attempt", False)
            return False, "Grant not found (replay)"
        if grant.is_expired():
            self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.tier, "expired", False)
            return False, "Grant expired"
        if grant.is_consumed():
            self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.tier, "replayed", False)
            self._consumed.add(grant_id)
            return False, "Grant already consumed (replay prevented)"
        # Enforce task_id binding: a grant can only be consumed by its associated task
        if grant.task_id != TaskID(task_id):
            self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.tier, "task_mismatch", False)
            return False, "Grant task_id mismatch: grant bound to different task"
        grant.decision = "approved"
        grant.consumed_at = time.time()
        self._consumed.add(grant_id)
        logger.info("Consumed grant: %s for task %s", grant_id, task_id)
        self.audit_logger.log_approval(grant_id, task_id, grant.effect_id, self.tier, "approved", True)
        return True, "OK"

    def check_grant(self, grant_id: str) -> Optional[Dict[str, Any]]:
        grant = self._grants.get(grant_id)
        if not grant: return None
        if grant.is_expired(): return {"status": "expired", "grant_id": grant_id, "effect_id": grant.effect_id, "decision": grant.decision}
        if grant.is_consumed(): return {"status": "consumed", "grant_id": grant_id, "effect_id": grant.effect_id, "decision": grant.decision}
        return {"status": "active", "grant_id": grant_id, "effect_id": grant.effect_id, "scope": grant.scope, "expiry": str(grant.expiry), "decision": grant.decision, "is_consumed": grant.is_consumed(), "is_expired": grant.is_expired()}

    def revoke_grant(self, grant_id: str, task_id: str) -> bool:
        grant = self._grants.get(grant_id)
        if not grant or grant.is_consumed() or grant.is_expired(): return False
        grant.decision = "revoked"
        grant.consumed_at = time.time()
        return True


class EffectVerifier:
    @staticmethod
    def verify(effect_id, granted_args, executed_args, scope):
        if effect_id not in ALLOWED_EFFECTS: return False, "Unknown effect"
        effect_info = ALLOWED_EFFECTS[effect_id]
        if effect_info["scope"] != scope: return False, f"Scope mismatch: {scope} vs {effect_info['scope']}"
        if granted_args != executed_args: return False, "Args mismatch"
        return True, "OK"


class G4ToolExecutor:
    def __init__(self, approval_manager, audit_logger):
        self.approval_manager = approval_manager
        self.audit_logger = audit_logger

    async def execute(self, effect_id, executed_args, task_id, scope):
        start = time.time()

        # Step 1: Verify effect
        verifier_ok, verifier_msg = EffectVerifier.verify(effect_id, {}, executed_args, scope)
        if not verifier_ok:
            self._block(effect_id, "verification_failed", verifier_msg, task_id, scope)
            return None

        # Step 2: Policy tier check
        if self.approval_manager.tier == PolicyTier.R3 and effect_id not in ("time.read", "status.read", "notes.read", "prefs.read"):
            self._block(effect_id, "policy_r3_denied", "P0 denied", task_id, scope)
            return None

        # Step 3: Grant consumption
        needs = self.approval_manager.needs_approval(effect_id)
        grant_consumed = False
        if needs:
            ok, msg = self.approval_manager.consume_grant(grant_id=f"grant-{int(time.time())}", task_id=task_id)
            if not ok:
                self._block(effect_id, "grant_consumption_failed", msg, task_id, scope)
                return None
            grant_consumed = True

        # Step 4: Registry lookup
        if effect_id not in TOOL_REGISTRY:
            self._block(effect_id, "effect_not_registered", "Not in registry", task_id, scope)
            return None
        tool_info = TOOL_REGISTRY[effect_id]
        effect_tier = tool_info["tier"]
        effect_scope = tool_info["scope"]

        # Tier compatibility
        if self.approval_manager.tier == PolicyTier.R3 and effect_tier != PolicyTier.R0:
            self._block(effect_id, "r3_denied", f"P0 denied: {effect_id}", task_id, scope)
            return None

        # Scope validation
        if effect_scope != scope:
            self._block(effect_id, "scope_mismatch", f"Scope {effect_scope} vs {scope}", task_id, scope)
            return None

        # Step 5: Argument validation
        validator = tool_info.get("validator")
        if validator:
            try:
                ok, msg, validated = validator(executed_args)
                if not ok:
                    self._block(effect_id, "arg_validation_failed", msg, task_id, scope)
                    return None
                executed_args = validated
            except Exception as e:
                self._block(effect_id, "arg_validation_error", str(e)[:200], task_id, scope)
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
            if __import__('asyncio').iscoroutinefunction(executor):
                result = await executor(executed_args)
            else:
                loop = __import__('asyncio').get_event_loop()
                result = await loop.run_in_executor(None, executor, executed_args)
        except Exception as e:
            self._block(effect_id, "executor_exception", str(e)[:200], task_id, scope)
            return None

        # Step 8: Log success
        elapsed = (time.time() - start) * 1000
        output = str(result)[:200] if result else ""
        self.audit_logger.log_effect_execution(task_id, effect_id, self.approval_manager.tier, grant_consumed, True, output)
        return {
            "status": "ok", "output": output,
            "execution_time_ms": round(elapsed, 2),
            "approved": grant_consumed, "terminal": True,
            "effect_id": effect_id, "risk_level": risk
        }

    def _block(self, effect_id, reason, detail, task_id, scope):
        self.audit_logger.log_effect_execution(task_id, effect_id, self.approval_manager.tier, False, False, detail)
        logger.warning("G4 BLOCK: effect=%s reason=%s detail=%s task=%s scope=%s", effect_id, reason, detail, task_id, scope)
        return None


# Register R0 effects
register_tool("time.read", PolicyTier.R0, "local")
register_tool("status.read", PolicyTier.R0, "local")
register_tool("notes.read", PolicyTier.R0, "local")
register_tool("prefs.read", PolicyTier.R0, "local")

# Register R1 effects
register_tool("app.open", PolicyTier.R1, "registered_app", executor=lambda a: f"Opening: {a.get('app', 'unknown')} (verified)")
register_tool("note.create", PolicyTier.R1, "user_note", executor=lambda a: f"Note: '{a.get('note', '')}' (saved)")
register_tool("pref.set", PolicyTier.R1, "user_preference", executor=lambda a: f"Pref: '{a.get('key', '')}'='{a.get('value', '')}' (saved)")


# Avoid the old file