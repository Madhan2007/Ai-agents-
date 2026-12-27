"""Desktop notification service with broker enforcement and safe escaping."""

from __future__ import annotations

import logging
import platform
import shutil
import subprocess
from typing import List

from ..contracts import (
    ActionReceipt,
    NotificationRequest,
    NotificationResult,
    PolicyBrokerProtocol,
)

logger = logging.getLogger(__name__)


def _escape_applescript(text: str) -> str:
    """Escape backslashes, quotes, and newlines for AppleScript string literals."""
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", " ")
        .replace("\n", " ")
    )


class DesktopNotificationService:
    """Displays local OS notifications after policy broker approval."""

    def __init__(
        self,
        policy_broker: PolicyBrokerProtocol,
        *,
        enabled: bool = True,
    ) -> None:
        self.policy_broker = policy_broker
        self.enabled = enabled

    def is_available(self) -> bool:
        system = platform.system()
        if system == "Darwin":
            return shutil.which("osascript") is not None
        if system == "Linux":
            return shutil.which("notify-send") is not None
        return False

    def send(self, request: NotificationRequest) -> NotificationResult:
        if not self.enabled:
            return NotificationResult(
                success=False,
                backend="disabled",
                outcome="DENIED",
                error_code="NOTIFICATIONS_DISABLED",
                error_message="Desktop notifications are disabled in configuration.",
            )

        receipt = self.policy_broker.authorize_and_record(
            effect_id="desktop.notify",
            scope="desktop_notification",
            task_id=request.task_id,
            args={"title": request.title[:80], "urgency": request.urgency},
            grant_id=request.grant_id,
        )
        if not receipt.allowed:
            return NotificationResult(
                success=False,
                backend="policy",
                outcome="DENIED",
                receipt=receipt,
                error_code="POLICY_DENIED",
                error_message=receipt.detail,
            )

        system = platform.system()
        if system == "Darwin":
            return self._send_macos(request, receipt)
        if system == "Linux":
            return self._send_linux(request, receipt)

        return NotificationResult(
            success=False,
            backend=system.lower() or "unknown",
            outcome="NOT_APPLIED",
            receipt=receipt,
            error_code="UNSUPPORTED_OS",
            error_message=f"Native notifications not implemented for {system}.",
        )

    def _send_macos(self, request: NotificationRequest, receipt: ActionReceipt) -> NotificationResult:
        osascript = shutil.which("osascript")
        if not osascript:
            return NotificationResult(
                success=False,
                backend="osascript",
                outcome="NOT_APPLIED",
                receipt=receipt,
                error_code="BINARY_MISSING",
                error_message="osascript not found.",
            )
        title = _escape_applescript(request.title[:100])
        msg = _escape_applescript(request.message[:400])
        script = f'display notification "{msg}" with title "{title}"'
        if request.subtitle:
            script += f' subtitle "{_escape_applescript(request.subtitle[:100])}"'
        if request.sound:
            script += ' sound name "default"'
        try:
            proc = subprocess.run(
                [osascript, "-e", script],
                capture_output=True,
                text=True,
                timeout=4.0,
                check=False,
            )
            if proc.returncode != 0:
                return NotificationResult(
                    success=False,
                    backend="osascript",
                    outcome="NOT_APPLIED",
                    receipt=receipt,
                    error_code="NOTIFY_FAILED",
                    error_message=(proc.stderr or "").strip()[:200] or f"osascript exit {proc.returncode}",
                )
            final = ActionReceipt(
                receipt_id=receipt.receipt_id,
                task_id=receipt.task_id,
                effect_id=receipt.effect_id,
                scope=receipt.scope,
                allowed=True,
                executed=True,
                policy_tier=receipt.policy_tier,
                outcome="APPLIED",
                detail="Notification displayed via osascript.",
            )
            return NotificationResult(success=True, backend="osascript", outcome="APPLIED", receipt=final)
        except (OSError, subprocess.SubprocessError) as exc:
            return NotificationResult(
                success=False,
                backend="osascript",
                outcome="NOT_APPLIED",
                receipt=receipt,
                error_code="NOTIFY_ERROR",
                error_message=str(exc),
            )

    def _send_linux(self, request: NotificationRequest, receipt: ActionReceipt) -> NotificationResult:
        notify_send = shutil.which("notify-send")
        if not notify_send:
            return NotificationResult(
                success=False,
                backend="notify-send",
                outcome="NOT_APPLIED",
                receipt=receipt,
                error_code="BINARY_MISSING",
                error_message="notify-send not found.",
            )
        cmd = [notify_send, "-u", request.urgency, request.title[:100], request.message[:400]]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=4.0, check=False)
            if proc.returncode != 0:
                return NotificationResult(
                    success=False,
                    backend="notify-send",
                    outcome="NOT_APPLIED",
                    receipt=receipt,
                    error_code="NOTIFY_FAILED",
                    error_message=(proc.stderr or "").strip()[:200],
                )
            final = ActionReceipt(
                receipt_id=receipt.receipt_id,
                task_id=receipt.task_id,
                effect_id=receipt.effect_id,
                scope=receipt.scope,
                allowed=True,
                executed=True,
                policy_tier=receipt.policy_tier,
                outcome="APPLIED",
                detail="Notification displayed via notify-send.",
            )
            return NotificationResult(success=True, backend="notify-send", outcome="APPLIED", receipt=final)
        except (OSError, subprocess.SubprocessError) as exc:
            return NotificationResult(
                success=False,
                backend="notify-send",
                outcome="NOT_APPLIED",
                receipt=receipt,
                error_code="NOTIFY_ERROR",
                error_message=str(exc),
            )


class FakeNotificationService:
    """In-memory fake notification service for automated tests."""

    def __init__(self, policy_broker: PolicyBrokerProtocol, *, should_fail: bool = False) -> None:
        self.policy_broker = policy_broker
        self.should_fail = should_fail
        self.sent: List[NotificationRequest] = []

    def is_available(self) -> bool:
        return True

    def send(self, request: NotificationRequest) -> NotificationResult:
        receipt = self.policy_broker.authorize_and_record(
            effect_id="desktop.notify",
            scope="desktop_notification",
            task_id=request.task_id,
            args={"title": request.title[:80]},
            grant_id=request.grant_id,
        )
        if not receipt.allowed:
            return NotificationResult(
                success=False,
                backend="fake",
                outcome="DENIED",
                receipt=receipt,
                error_code="POLICY_DENIED",
                error_message=receipt.detail,
            )
        if self.should_fail:
            return NotificationResult(
                success=False,
                backend="fake",
                outcome="NOT_APPLIED",
                receipt=receipt,
                error_code="SIMULATED_ERROR",
                error_message="Simulated notification error.",
            )
        self.sent.append(request)
        return NotificationResult(success=True, backend="fake", outcome="APPLIED", receipt=receipt)
