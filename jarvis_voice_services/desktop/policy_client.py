"""Security and permission broker integration for desktop services.

Every computer action (app launch, desktop notification, etc.) MUST pass
through a PolicyBrokerProtocol returning an ActionReceipt. Deny-by-default.
Does not modify ``jarvis/security/policy_broker.py``.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from ..contracts import ActionReceipt, new_id

logger = logging.getLogger(__name__)

# Scoped desktop effect catalog (mirrors JARVIS P0 risk tiers R0-R3).
DESKTOP_EFFECT_POLICY: Dict[str, Dict[str, str]] = {
    "app.open": {"tier": "R1", "scope": "registered_app"},
    "desktop.notify": {"tier": "R1", "scope": "desktop_notification"},
    "tray.update": {"tier": "R0", "scope": "local_ui"},
    "hotkey.register": {"tier": "R1", "scope": "desktop_hotkey"},
    "system.read": {"tier": "R0", "scope": "local"},
}

TIER_ORDER = {"R0": 0, "R1": 1, "R2": 2, "R3": 3}


class JarvisPolicyBrokerClient:
    """Routes desktop service authorization through JARVIS's policy broker."""

    def __init__(self, *, max_tier: str = "R1", audit_enabled: bool = True) -> None:
        if max_tier not in TIER_ORDER:
            raise ValueError(f"Invalid policy tier: {max_tier}")
        self.max_tier = max_tier
        self._audit_logger: Any = None
        self._approval_manager: Any = None
        self.receipts: List[ActionReceipt] = []

        if audit_enabled:
            try:
                from jarvis.security.policy_broker import ApprovalManager, AuditLogger  # type: ignore[import-not-found]
                self._audit_logger = AuditLogger()
                self._approval_manager = ApprovalManager(audit_logger=self._audit_logger)
                self._approval_manager.set_policy_tier(max_tier)
            except Exception as exc:
                logger.debug("Using standalone policy enforcement (%s)", exc)

    def set_max_tier(self, tier: str) -> None:
        if tier not in TIER_ORDER:
            raise ValueError(f"Invalid policy tier: {tier}")
        self.max_tier = tier
        if self._approval_manager is not None:
            self._approval_manager.set_policy_tier(tier)

    def authorize_and_record(
        self,
        *,
        effect_id: str,
        scope: str,
        task_id: str,
        args: Dict[str, Any],
        grant_id: Optional[str] = None,
    ) -> ActionReceipt:
        receipt_id = new_id("rcpt")
        spec = DESKTOP_EFFECT_POLICY.get(effect_id)
        if spec is None:
            return self._record(
                ActionReceipt(
                    receipt_id=receipt_id,
                    task_id=task_id,
                    effect_id=effect_id,
                    scope=scope,
                    allowed=False,
                    executed=False,
                    policy_tier="UNKNOWN",
                    outcome="DENIED",
                    detail=f"Effect '{effect_id}' is not in the desktop policy allowlist (deny-by-default).",
                )
            )

        required_tier = spec["tier"]
        expected_scope = spec["scope"]
        if scope != expected_scope:
            return self._record(
                ActionReceipt(
                    receipt_id=receipt_id,
                    task_id=task_id,
                    effect_id=effect_id,
                    scope=scope,
                    allowed=False,
                    executed=False,
                    policy_tier=required_tier,
                    outcome="DENIED",
                    detail=f"Scope mismatch: got '{scope}', expected '{expected_scope}'.",
                )
            )

        # In P0, R3 blocks all non-R0 actions.
        if self.max_tier == "R3" and required_tier != "R0":
            return self._record(
                ActionReceipt(
                    receipt_id=receipt_id,
                    task_id=task_id,
                    effect_id=effect_id,
                    scope=scope,
                    allowed=False,
                    executed=False,
                    policy_tier="R3",
                    outcome="DENIED",
                    detail=f"Policy tier R3 denies non-read effect '{effect_id}'.",
                )
            )

        if TIER_ORDER[required_tier] > TIER_ORDER[self.max_tier]:
            return self._record(
                ActionReceipt(
                    receipt_id=receipt_id,
                    task_id=task_id,
                    effect_id=effect_id,
                    scope=scope,
                    allowed=False,
                    executed=False,
                    policy_tier=required_tier,
                    outcome="DENIED",
                    detail=(
                        f"Effect '{effect_id}' requires tier {required_tier}, "
                        f"above configured ceiling {self.max_tier}."
                    ),
                )
            )

        # R2 actions require an explicit one-time grant.
        if required_tier == "R2":
            if not grant_id or self._approval_manager is None:
                return self._record(
                    ActionReceipt(
                        receipt_id=receipt_id,
                        task_id=task_id,
                        effect_id=effect_id,
                        scope=scope,
                        allowed=False,
                        executed=False,
                        policy_tier=required_tier,
                        outcome="DENIED",
                        detail="R2 action requires a valid one-time approval grant.",
                    )
                )
            ok, msg = self._approval_manager.consume_grant(grant_id, task_id)
            if not ok:
                return self._record(
                    ActionReceipt(
                        receipt_id=receipt_id,
                        task_id=task_id,
                        effect_id=effect_id,
                        scope=scope,
                        allowed=False,
                        executed=False,
                        policy_tier=required_tier,
                        outcome="DENIED",
                        detail=f"Grant rejected: {msg}",
                    )
                )

        safe_detail = f"Authorized args keys={sorted(args.keys())}"
        receipt = ActionReceipt(
            receipt_id=receipt_id,
            task_id=task_id,
            effect_id=effect_id,
            scope=scope,
            allowed=True,
            executed=False,
            policy_tier=required_tier,
            outcome="APPLIED",
            detail=safe_detail,
        )
        return self._record(receipt)

    def _record(self, receipt: ActionReceipt) -> ActionReceipt:
        self.receipts.append(receipt)
        if self._audit_logger is not None:
            try:
                from jarvis.security.policy_broker import PolicyTier as BrokerTier  # type: ignore[import-not-found]
                tier_enum = getattr(BrokerTier, receipt.policy_tier, BrokerTier.R3)
                self._audit_logger.log_effect_execution(
                    task_id=receipt.task_id,
                    effect_id=receipt.effect_id,
                    tier=tier_enum,
                    approved=receipt.allowed,
                    success=receipt.allowed,
                    output=receipt.detail[:180],
                )
            except Exception:
                pass
        return receipt


class StrictFakePolicyBroker:
    """Configurable test policy broker for unit/security denial tests."""

    def __init__(self, *, allow_effects: Optional[set[str]] = None, deny_all: bool = False) -> None:
        self.allow_effects = allow_effects
        self.deny_all = deny_all
        self.decisions: List[ActionReceipt] = []

    def authorize_and_record(
        self,
        *,
        effect_id: str,
        scope: str,
        task_id: str,
        args: Dict[str, Any],  # noqa: ARG002
        grant_id: Optional[str] = None,  # noqa: ARG002
    ) -> ActionReceipt:
        allowed = (not self.deny_all) and (
            self.allow_effects is None or effect_id in self.allow_effects
        )
        receipt = ActionReceipt(
            receipt_id=new_id("rcpt"),
            task_id=task_id,
            effect_id=effect_id,
            scope=scope,
            allowed=allowed,
            executed=False,
            policy_tier="R1" if allowed else "R3",
            outcome="APPLIED" if allowed else "DENIED",
            detail="Allowed by fake broker." if allowed else f"Denied '{effect_id}' by fake broker.",
        )
        self.decisions.append(receipt)
        return receipt
