"""Secured local loopback HTTP/JSON bridge for JARVIS Desktop.

Security contract:
- Binds strictly to 127.0.0.1 (refuses non-loopback hosts).
- Requires X-Jarvis-Token matching JARVIS_BRIDGE_TOKEN via constant-time compare.
- Validates Host and Origin headers to block DNS rebinding and cross-site requests.
- Enforces max request body size (64 KiB).
- Exposes only typed allowlisted operations; zero arbitrary shell execution.
- Reads/writes existing JARVIS SQLite contracts safely without modifying jarvis/.
- Keeps secrets out of responses and audit logs.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

# Ensure repo root is importable for existing JARVIS domain contracts
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

MAX_BODY_BYTES = 64 * 1024
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
ALLOWED_ORIGIN_RE = re.compile(
    r"^(https?://(127\.0\.0\.1|localhost)(:\d{1,5})?|tauri://localhost|https://tauri\.localhost)$"
)

# Graceful optional imports from jarvis backend (never bypassed when unavailable)
try:
    from jarvis.domain.contracts import Task as DomainTask, TaskID, TaskStatus, Route, ISO8601
    from jarvis.domain.sqlite_repo import TaskRepository, init_persistent_db
    from jarvis.cli import match_intent_anchored, extract_args, determine_route_anchored, REQUIRED_ARGS
    HAS_JARVIS_BACKEND = True
except Exception:
    HAS_JARVIS_BACKEND = False
    REQUIRED_ARGS = {}

try:
    from jarvis.security.policy_broker import (
        ApprovalManager as BackendApprovalManager,
        AuditLogger as BackendAuditLogger,
    )
    HAS_POLICY_BROKER = True
except Exception:
    HAS_POLICY_BROKER = False

try:
    from jarvis_desktop_bridge.preflight import run_preflight_checks
except Exception:  # pragma: no cover - local sibling import fallback
    from .preflight import run_preflight_checks  # type: ignore[no-redef]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def redact_text(value: str) -> str:
    """Redact common secret patterns before returning or logging strings."""
    if not value:
        return value
    value = re.sub(r"(sk-|gsk_|AIza)[A-Za-z0-9_\-]{8,}", "[REDACTED_KEY]", value)
    value = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}", r"\1[REDACTED]", value)
    return value


def canonical_args_hash(payload: Dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def is_loopback_host(host: str) -> bool:
    clean = host.strip().lower()
    return clean in LOOPBACK_HOSTS


def is_valid_host_header(host_header: str, bound_port: int) -> bool:
    if not host_header:
        return False
    lower = host_header.strip().lower()
    allowed = {
        f"127.0.0.1:{bound_port}",
        f"localhost:{bound_port}",
        "127.0.0.1",
        "localhost",
    }
    return lower in allowed


def is_valid_origin(origin: Optional[str]) -> bool:
    if not origin:
        # Non-browser local clients (e.g., unit tests, curl) may omit Origin; token still required.
        return True
    return bool(ALLOWED_ORIGIN_RE.match(origin.strip()))


class BridgeStore:
    """In-memory + optional SQLite-backed state for the local bridge session."""

    def __init__(self, use_persistent_db: bool = True, clock: Optional[Callable[[], str]] = None) -> None:
        self._lock = threading.RLock()
        self._clock = clock or utc_now
        self._repo = None
        self._audit_logger = None
        self._approval_manager = None
        self._voice_state = "idle"
        if HAS_POLICY_BROKER and use_persistent_db:
            try:
                self._audit_logger = BackendAuditLogger()
                self._approval_manager = BackendApprovalManager(audit_logger=self._audit_logger)
                self._approval_manager.set_policy_tier("R0")
            except Exception:
                self._audit_logger = None
                self._approval_manager = None
        if use_persistent_db and HAS_JARVIS_BACKEND:
            try:
                db_path = init_persistent_db()
                self._repo = TaskRepository(db_path)
            except Exception:
                self._repo = None

        self.emergency_stopped = False
        self.stop_reason: Optional[str] = None
        self.stop_at: Optional[str] = None
        self.tasks: List[Dict[str, Any]] = []
        self.messages: List[Dict[str, Any]] = [
            {
                "id": "msg-welcome",
                "role": "assistant",
                "content": (
                    "JARVIS local bridge is active. Deterministic local commands run offline with zero "
                    "external calls. Auxiliary APIs remain disabled until explicitly enabled."
                ),
                "route": "local",
                "status": "OK",
                "timestamp": self._clock(),
                "source": "typed",
            }
        ]
        self.memories: List[Dict[str, Any]] = [
            {
                "id": "mem-1",
                "kind": "preference",
                "content": "Primary editor is VS Code",
                "provenance": "user",
                "trust": "high",
                "sensitivity": "internal",
                "created_at": self._clock(),
                "updated_at": self._clock(),
                "expires_at": None,
            }
        ]
        self.approvals: List[Dict[str, Any]] = []
        self.logs: List[Dict[str, Any]] = []
        self.settings: Dict[str, Any] = {
            "bridge_mode": "live",
            "bridge_url": "http://127.0.0.1:8765",
            "audio_device": "System Default Microphone",
            "tts_voice": "Local System Voice (Generic)",
            "tts_speed": 1.0,
            "voice_language": "en-US",
            "voice_muted": False,
            "push_to_talk_key": "Space",
            "retention_days": 30,
            "auxiliary_enabled": False,
            "paid_overage_consent": False,
            "paid_budget_usd": 0,
            "default_policy_tier": "R0",
            "opencode_enabled": True,
            "agy_backup_enabled": True,
            "reserve_margin_percent": 20,
            "wizard_completed": False,
            "workspace_path": "",
        }
        self._append_log("system", "info", "bridge.started", {"backend_loaded": HAS_JARVIS_BACKEND})

    def _append_log(self, category: str, level: str, event: str, detail: Dict[str, Any], task_id: Optional[str] = None) -> None:
        safe_detail = {k: redact_text(str(v)) if isinstance(v, str) else v for k, v in detail.items()}
        entry = {
            "id": f"log-{uuid.uuid4().hex[:10]}",
            "timestamp": self._clock(),
            "category": category,
            "level": level,
            "event": event,
            "task_id": task_id,
            "detail": safe_detail,
        }
        self.logs.insert(0, entry)
        if len(self.logs) > 250:
            self.logs = self.logs[:250]

    def get_health(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "mode": "live",
                "backend_loaded": HAS_JARVIS_BACKEND,
                "policy_broker_loaded": HAS_POLICY_BROKER,
                "sqlite_connected": self._repo is not None,
                "emergency_stopped": self.emergency_stopped,
                "stop_reason": self.stop_reason,
                "timestamp": self._clock(),
                "excluded_inputs": ["image", "camera", "video", "visual-screen"],
            }

    def get_preflight(self) -> Dict[str, Any]:
        with self._lock:
            aux_enabled = bool(self.settings.get("auxiliary_enabled", False))
        return run_preflight_checks(auxiliary_enabled=aux_enabled)

    def get_voice_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "state": self._voice_state,
                "muted": bool(self.settings.get("voice_muted", False)),
                "language": str(self.settings.get("voice_language", "en-US")),
                "audio_device": str(self.settings.get("audio_device", "System Default Microphone")),
                "tts_voice": str(self.settings.get("tts_voice", "Local System Voice (Generic)")),
                "push_to_talk_key": str(self.settings.get("push_to_talk_key", "Space")),
                "backend_connected": HAS_JARVIS_BACKEND,
                "note": "Connect jarvis_voice_services worker for live local audio capture and STT.",
            }

    def get_tray_state(self) -> Dict[str, Any]:
        with self._lock:
            pending = sum(1 for a in self.approvals if not a.get("consumed_at") and a.get("decision") == "pending")
            active = sum(
                1 for t in self.tasks
                if t["status"] in {"RECEIVED", "ROUTED", "WAITING_APPROVAL", "RUNNING", "VERIFYING"}
            )
            return {
                "voice_state": self._voice_state,
                "tooltip": (
                    "JARVIS — Emergency Stop Active"
                    if self.emergency_stopped
                    else f"JARVIS — Local Ready ({active} active, {pending} approval)"
                ),
                "microphone_active": self._voice_state == "listening",
                "muted": bool(self.settings.get("voice_muted", False)),
                "backend_connected": HAS_JARVIS_BACKEND,
                "emergency_stopped": self.emergency_stopped,
                "pending_approvals": pending,
                "active_tasks": active,
            }

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "health": self.get_health(),
                "messages": list(self.messages),
                "tasks": list(self.tasks),
                "memories": list(self.memories),
                "approvals": list(self.approvals),
                "engines": self.get_engines(),
                "quotas": self.get_quotas(),
                "logs": list(self.logs),
                "settings": dict(self.settings),
            }

    def get_engines(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": "opencode",
                "name": "OpenCode CLI",
                "role": "primary",
                "enabled": bool(self.settings.get("opencode_enabled", True)),
                "status": "offline",
                "version": "not-probed",
                "model_allowlist": [],
                "sandbox_verified": False,
                "capabilities": ["json_stream", "session_tracking"],
                "session_id": None,
                "last_probe_at": None,
                "note": "No live CLI probe executed yet (E01/E06 verification gate pending).",
            },
            {
                "id": "agy",
                "name": "Antigravity (AGY)",
                "role": "backup",
                "enabled": bool(self.settings.get("agy_backup_enabled", True)),
                "status": "offline",
                "version": "not-probed",
                "model_allowlist": [],
                "sandbox_verified": False,
                "capabilities": ["headless_json", "sandbox_flag"],
                "session_id": None,
                "last_probe_at": None,
                "note": "Backup activates only after safe reconciliation and budget check (E02/E05 pending).",
            },
        ]

    def get_quotas(self) -> List[Dict[str, Any]]:
        aux_enabled = bool(self.settings.get("auxiliary_enabled", False))
        margin = int(self.settings.get("reserve_margin_percent", 20))
        return [
            {
                "provider": "groq",
                "label": "Groq",
                "order": 1,
                "enabled": aux_enabled,
                "status": "disabled" if not aux_enabled else "unknown",
                "usage_certainty": "unknown",
                "rpm_used": 0,
                "rpm_limit": None,
                "tpm_used": 0,
                "tpm_limit": None,
                "rpd_used": 0,
                "rpd_limit": None,
                "reserve_margin_percent": margin,
                "cooldown_until": None,
                "paid_fallback_blocked": True,
                "note": "Disabled by default (P0). Configure authorized limits before enabling.",
            },
            {
                "provider": "openrouter",
                "label": "OpenRouter",
                "order": 2,
                "enabled": aux_enabled,
                "status": "disabled" if not aux_enabled else "unknown",
                "usage_certainty": "unknown",
                "rpm_used": 0,
                "rpm_limit": None,
                "tpm_used": 0,
                "tpm_limit": None,
                "rpd_used": 0,
                "rpd_limit": None,
                "reserve_margin_percent": margin,
                "cooldown_until": None,
                "paid_fallback_blocked": True,
                "note": "Free-tier allowlist only; no paid fallback without owner consent.",
            },
            {
                "provider": "gemini",
                "label": "Gemini API",
                "order": 3,
                "enabled": aux_enabled,
                "status": "disabled" if not aux_enabled else "unknown",
                "usage_certainty": "unknown",
                "rpm_used": 0,
                "rpm_limit": None,
                "tpm_used": 0,
                "tpm_limit": None,
                "rpd_used": 0,
                "rpd_limit": None,
                "reserve_margin_percent": margin,
                "cooldown_until": None,
                "paid_fallback_blocked": True,
                "note": "Project-level quotas not yet configured. RPD resets at Pacific midnight.",
            },
        ]

    def handle_chat(self, text: str, source: str = "typed") -> Dict[str, Any]:
        clean = redact_text(text.strip())
        if not clean:
            raise ValueError("Message text must not be empty")
        if source not in {"typed", "voice"}:
            raise ValueError("Only 'typed' and 'voice' input sources are permitted")

        with self._lock:
            now = self._clock()
            # "stop" bypasses routing immediately
            if clean.lower() in {"stop", "emergency stop", "cancel all"}:
                return self.emergency_stop("User issued stop command")

            if self.emergency_stopped:
                msg = {
                    "id": f"msg-{uuid.uuid4().hex[:10]}",
                    "role": "assistant",
                    "content": "Emergency stop is active. Resume the system before submitting new requests.",
                    "route": "local",
                    "status": "CANCELLED",
                    "timestamp": now,
                    "source": "typed",
                }
                self.messages.append(msg)
                return {"message": msg, "task": None}

            user_msg = {
                "id": f"msg-{uuid.uuid4().hex[:10]}",
                "role": "user",
                "content": clean,
                "route": "local",
                "status": "RECEIVED",
                "timestamp": now,
                "source": source,
            }
            self.messages.append(user_msg)

            task_id = str(uuid.uuid4())
            intent_name = "NONE"
            args: Dict[str, Any] = {}
            route_value = "local"
            reply = ""
            cmd_status = "OK"
            task_status = "COMPLETED"

            start_ms = time.perf_counter()
            if HAS_JARVIS_BACKEND:
                intent, raw_args = match_intent_anchored(clean)
                intent_name = intent.name
                required = REQUIRED_ARGS.get(intent, []) if isinstance(REQUIRED_ARGS, dict) else []
                extracted = extract_args(intent, raw_args, required)
                args = extracted if isinstance(extracted, dict) else {}
                route_enum = determine_route_anchored(intent, args)
                route_value = route_enum.value
            else:
                # Deny-by-default: refuse to bypass policy enforcement or fabricate results without jarvis core.
                reply = (
                    "JARVIS backend modules could not be loaded. Refusing to bypass policy enforcement "
                    "or fabricate local execution results."
                )
                cmd_status = "UNAVAILABLE"
                task_status = "FAILED"
                route_value = "local"

            lower = clean.lower()
            if not HAS_JARVIS_BACKEND:
                pass
            elif intent_name == "TIME" or lower in {"time", "what time is it"}:
                local_t = datetime.now().strftime("%H:%M:%S")
                reply = f"Current local time: {local_t} (deterministic local command — zero external calls)."
                route_value = "local"
            elif intent_name == "STATUS" or lower == "status":
                reply = (
                    f"JARVIS local bridge operational. Tasks recorded: {len(self.tasks)}. "
                    f"Memories: {len(self.memories)}. Auxiliary APIs: "
                    f"{'enabled' if self.settings.get('auxiliary_enabled') else 'disabled (P0 default)'}."
                )
                route_value = "local"
            elif intent_name == "CREATE_NOTE" or lower.startswith("remember "):
                note_text = args.get("note") or clean[len("remember "):].strip()
                if note_text:
                    mem = {
                        "id": f"mem-{uuid.uuid4().hex[:8]}",
                        "kind": "note",
                        "content": note_text,
                        "provenance": "user",
                        "trust": "high",
                        "sensitivity": "internal",
                        "created_at": now,
                        "updated_at": now,
                        "expires_at": None,
                    }
                    self.memories.insert(0, mem)
                    reply = f"Saved note locally: \"{note_text}\" (provenance: user, zero external calls)."
                    route_value = "local"
                else:
                    reply = "Please specify the note text to remember."
                    cmd_status = "AMBIGUOUS"
                    task_status = "FAILED"
            elif intent_name == "DELETE" or "delete " in lower:
                reply = (
                    "Policy tier R3 denied: deletion is blocked in P0 mode. "
                    "Neither typed text nor voice grants destructive permission."
                )
                cmd_status = "DENIED"
                task_status = "FAILED"
                route_value = "local"
            else:
                reply = (
                    "No deterministic local command matched. External agent engines (OpenCode/AGY) "
                    "and auxiliary APIs are not connected to this local bridge session yet, so this request "
                    "was not fabricated or sent externally."
                )
                cmd_status = "UNSUPPORTED"
                task_status = "FAILED"
                route_value = "local"

            elapsed_ms = round((time.perf_counter() - start_ms) * 1000, 2)
            task = {
                "id": task_id,
                "session_id": "desktop-session-local",
                "request_ref": clean[:120],
                "source": source,
                "status": task_status,
                "route": route_value,
                "policy_tier": "R3" if cmd_status == "DENIED" else ("R1" if intent_name == "CREATE_NOTE" else "R0"),
                "priority": 1,
                "outcome": cmd_status,
                "created_at": now,
                "updated_at": now,
                "version": 2,
                "steps": [
                    {"label": "Received", "status": "done", "timestamp": now},
                    {"label": "Routed", "status": "done", "timestamp": now},
                    {"label": "Policy check", "status": "denied" if cmd_status == "DENIED" else "done", "timestamp": now},
                    {"label": "Verified", "status": "done" if task_status == "COMPLETED" else "failed", "timestamp": now},
                ],
                "elapsed_ms": elapsed_ms,
                "summary": reply,
            }
            self.tasks.insert(0, task)

            if self._repo is not None:
                try:
                    dt = DomainTask(
                        id=TaskID(task_id),
                        session_id="desktop-session-local",
                        request_ref=clean[:120],
                        source="voice" if source == "voice" else "typed",
                        status=TaskStatus.COMPLETED if task_status == "COMPLETED" else TaskStatus.FAILED,
                        route=Route.LOCAL,
                        outcome=cmd_status,
                    )
                    self._repo.save(dt)
                except Exception:
                    pass

            assistant_msg = {
                "id": f"msg-{uuid.uuid4().hex[:10]}",
                "role": "assistant",
                "content": reply,
                "route": route_value,
                "status": cmd_status,
                "task_id": task_id,
                "elapsed_ms": elapsed_ms,
                "timestamp": now,
                "source": "typed",
            }
            self.messages.append(assistant_msg)
            self._append_log(
                "task",
                "warning" if cmd_status == "DENIED" else "info",
                f"task.{task_status.lower()}",
                {"route": route_value, "outcome": cmd_status, "elapsed_ms": elapsed_ms},
                task_id=task_id,
            )
            return {"message": assistant_msg, "user_message": user_msg, "task": task}

    def create_memory(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        content = redact_text(str(payload.get("content", "")).strip())
        if not content:
            raise ValueError("Memory content is required")
        kind = payload.get("kind", "note")
        if kind not in {"note", "preference", "instruction", "context"}:
            raise ValueError("Invalid memory kind")
        sensitivity = payload.get("sensitivity", "internal")
        if sensitivity not in {"public", "internal", "sensitive"}:
            raise ValueError("Invalid sensitivity level")
        with self._lock:
            now = self._clock()
            record = {
                "id": f"mem-{uuid.uuid4().hex[:8]}",
                "kind": kind,
                "content": content,
                "provenance": "user",
                "trust": "high",
                "sensitivity": sensitivity,
                "created_at": now,
                "updated_at": now,
                "expires_at": payload.get("expires_at") or None,
            }
            self.memories.insert(0, record)
            self._append_log("memory", "info", "memory.created", {"kind": kind, "sensitivity": sensitivity})
            return record

    def update_memory(self, mem_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            for item in self.memories:
                if item["id"] == mem_id:
                    if "content" in payload:
                        content = redact_text(str(payload["content"]).strip())
                        if not content:
                            raise ValueError("Memory content cannot be empty")
                        item["content"] = content
                    if "sensitivity" in payload and payload["sensitivity"] in {"public", "internal", "sensitive"}:
                        item["sensitivity"] = payload["sensitivity"]
                    if "expires_at" in payload:
                        item["expires_at"] = payload["expires_at"] or None
                    item["updated_at"] = self._clock()
                    self._append_log("memory", "info", "memory.updated", {"memory_id": mem_id})
                    return dict(item)
        raise KeyError(f"Memory not found: {mem_id}")

    def delete_memory(self, mem_id: str) -> bool:
        with self._lock:
            before = len(self.memories)
            self.memories = [m for m in self.memories if m["id"] != mem_id]
            if len(self.memories) < before:
                self._append_log("memory", "info", "memory.deleted", {"memory_id": mem_id})
                return True
        return False

    def cancel_task(self, task_id: str) -> Dict[str, Any]:
        with self._lock:
            for task in self.tasks:
                if task["id"] == task_id:
                    now = self._clock()
                    if task["status"] in {"COMPLETED", "FAILED", "CANCELLED"}:
                        return dict(task)
                    task["status"] = "CANCELLED"
                    task["outcome"] = "CANCELLED"
                    task["updated_at"] = now
                    task["version"] = int(task.get("version", 1)) + 1
                    task["summary"] = "Cancelled by user via desktop bridge. No further steps dispatched."
                    task["steps"] = [
                        {**s, "status": "cancelled", "timestamp": now}
                        if s.get("status") in {"active", "pending"}
                        else s
                        for s in task.get("steps", [])
                    ]
                    if self._audit_logger is not None:
                        try:
                            self._audit_logger.log_cancellation(task_id, "task.cancel", "desktop_ui_request")
                        except Exception:
                            pass
                    if self._repo is not None:
                        try:
                            self._repo.update_status(TaskID(task_id), TaskStatus.CANCELLED)
                        except Exception:
                            pass
                    self._append_log("task", "warning", "task.cancelled", {"source": "desktop_ui"}, task_id=task_id)
                    return dict(task)
        raise KeyError(f"Task not found: {task_id}")

    def decide_approval(self, grant_id: str, decision: str) -> Dict[str, Any]:
        if decision not in {"approve", "deny"}:
            raise ValueError("Decision must be 'approve' or 'deny'")
        with self._lock:
            for item in self.approvals:
                if item["grant_id"] == grant_id:
                    if item.get("consumed_at"):
                        raise ValueError("Grant already consumed (replay rejected)")
                    # Never bypass policy: R3 actions cannot be approved in P0.
                    if decision == "approve" and item.get("policy_tier") == "R3":
                        raise ValueError("Policy tier R3 actions cannot be approved in P0.")
                    # Delegate approval/denial enforcement to the real JARVIS backend ApprovalManager.
                    if decision == "approve":
                        if self._approval_manager is None:
                            raise ValueError(
                                "Real JARVIS policy broker is unavailable; refusing to approve without backend authorization."
                            )
                        ok, msg = self._approval_manager.consume_grant(grant_id, str(item.get("task_id", "")))
                        if not ok:
                            raise ValueError(f"Policy broker rejected grant: {msg}")
                    elif self._approval_manager is not None:
                        self._approval_manager.revoke_grant(grant_id, str(item.get("task_id", "")))
                    item["decision"] = decision
                    item["consumed_at"] = self._clock()
                    self._append_log(
                        "security",
                        "warning" if decision == "approve" else "info",
                        f"approval.{decision}",
                        {"grant_id": grant_id, "effect_id": item.get("effect_id")},
                        task_id=item.get("task_id"),
                    )
                    return dict(item)
        raise KeyError(f"Approval grant not found: {grant_id}")

    def update_settings(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        allowed_keys = set(self.settings.keys())
        with self._lock:
            for key, value in patch.items():
                if key not in allowed_keys:
                    continue
                if key == "paid_budget_usd":
                    num = float(value)
                    if num < 0:
                        raise ValueError("Paid budget cannot be negative")
                    if num > 0 and not (patch.get("paid_overage_consent") or self.settings.get("paid_overage_consent")):
                        raise ValueError("Paid overage requires explicit owner consent")
                    self.settings[key] = num
                else:
                    self.settings[key] = value
            self._append_log("settings", "info", "settings.updated", {"keys": sorted(k for k in patch if k in allowed_keys)})
            return dict(self.settings)

    def emergency_stop(self, reason: str = "Emergency stop triggered from desktop UI") -> Dict[str, Any]:
        with self._lock:
            now = self._clock()
            self.emergency_stopped = True
            self.stop_reason = reason
            self.stop_at = now
            cancelled_count = 0
            for task in self.tasks:
                if task["status"] in {"RECEIVED", "ROUTED", "WAITING_APPROVAL", "RUNNING", "VERIFYING"}:
                    task["status"] = "CANCELLED"
                    task["outcome"] = "CANCELLED"
                    task["updated_at"] = now
                    cancelled_count += 1
            for grant in self.approvals:
                if not grant.get("consumed_at"):
                    grant["decision"] = "deny"
                    grant["consumed_at"] = now
            self._append_log(
                "security",
                "error",
                "system.emergency_stop",
                {"reason": reason, "cancelled_tasks": cancelled_count},
            )
            return {
                "stopped": True,
                "reason": reason,
                "stopped_at": now,
                "cancelled_tasks": cancelled_count,
                "reconciliation_required": False,
            }

    def resume_system(self) -> Dict[str, Any]:
        with self._lock:
            self.emergency_stopped = False
            self.stop_reason = None
            self.stop_at = None
            self._append_log("security", "info", "system.resumed", {})
            return {"stopped": False, "resumed_at": self._clock()}


def create_handler(store: BridgeStore, token: str, bound_port: int) -> type[BaseHTTPRequestHandler]:
    class JarvisBridgeHandler(BaseHTTPRequestHandler):
        server_version = "JarvisLocalBridge/0.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Suppress raw request logging to avoid leaking transcripts or headers.
            return

        def _set_cors(self, origin: Optional[str]) -> None:
            if origin and is_valid_origin(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Jarvis-Token")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")

        def _send_json(self, code: int, body: Dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self._set_cors(self.headers.get("Origin"))
            self.end_headers()
            self.wfile.write(raw)

        def _authorize(self) -> bool:
            host_header = self.headers.get("Host", "")
            if not is_valid_host_header(host_header, bound_port):
                self._send_json(403, {"error": "Invalid Host header (loopback only)"})
                return False
            origin = self.headers.get("Origin")
            if not is_valid_origin(origin):
                self._send_json(403, {"error": "Origin not allowed"})
                return False
            supplied = self.headers.get("X-Jarvis-Token", "")
            if not supplied or not hmac.compare_digest(supplied, token):
                self._send_json(401, {"error": "Missing or invalid bridge session token"})
                return False
            return True

        def _read_json(self) -> Dict[str, Any]:
            length_str = self.headers.get("Content-Length", "0")
            try:
                length = int(length_str)
            except ValueError:
                raise ValueError("Invalid Content-Length header")
            if length < 0 or length > MAX_BODY_BYTES:
                raise ValueError(f"Request body exceeds limit ({MAX_BODY_BYTES} bytes)")
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            return data

        def do_OPTIONS(self) -> None:
            origin = self.headers.get("Origin")
            if not is_valid_origin(origin):
                self._send_json(403, {"error": "Origin not allowed"})
                return
            self.send_response(204)
            self._set_cors(origin)
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            # Health ping requires valid Host/Origin but omits secret data; token required for all other routes.
            if path == "/v1/health":
                if not is_valid_host_header(self.headers.get("Host", ""), bound_port):
                    self._send_json(403, {"error": "Invalid Host header"})
                    return
                if not is_valid_origin(self.headers.get("Origin")):
                    self._send_json(403, {"error": "Origin not allowed"})
                    return
                self._send_json(200, store.get_health())
                return

            if not self._authorize():
                return

            if path == "/v1/snapshot":
                self._send_json(200, store.get_snapshot())
            elif path == "/v1/tasks":
                self._send_json(200, {"tasks": store.tasks})
            elif path == "/v1/memories":
                self._send_json(200, {"memories": store.memories})
            elif path == "/v1/approvals":
                self._send_json(200, {"approvals": store.approvals})
            elif path == "/v1/engines":
                self._send_json(200, {"engines": store.get_engines()})
            elif path == "/v1/quotas":
                self._send_json(200, {"quotas": store.get_quotas()})
            elif path == "/v1/logs":
                qs = parse_qs(parsed.query)
                category = qs.get("category", [None])[0]
                logs = [l for l in store.logs if not category or l["category"] == category]
                self._send_json(200, {"logs": logs})
            elif path == "/v1/settings":
                self._send_json(200, {"settings": store.settings})
            elif path == "/v1/preflight":
                self._send_json(200, store.get_preflight())
            elif path == "/v1/voice/status":
                self._send_json(200, store.get_voice_status())
            elif path == "/v1/tray/state":
                self._send_json(200, store.get_tray_state())
            else:
                self._send_json(404, {"error": "Endpoint not found"})

        def do_POST(self) -> None:
            if not self._authorize():
                return
            path = urlparse(self.path).path
            try:
                body = self._read_json()
                if path == "/v1/chat":
                    result = store.handle_chat(str(body.get("text", "")), str(body.get("source", "typed")))
                    self._send_json(200, result)
                elif path == "/v1/chat/stream":
                    result = store.handle_chat(str(body.get("text", "")), str(body.get("source", "typed")))
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Connection", "close")
                    self._set_cors(self.headers.get("Origin"))
                    self.end_headers()

                    def _emit(event_name: str, payload: Dict[str, Any]) -> None:
                        chunk = f"event: {event_name}\ndata: {json.dumps(payload)}\n\n".encode("utf-8")
                        self.wfile.write(chunk)
                        self.wfile.flush()

                    task_obj = result.get("task")
                    if task_obj:
                        _emit("task.received", {"task_id": task_obj["id"], "status": "RECEIVED"})
                        _emit("task.routed", {"task_id": task_obj["id"], "route": task_obj["route"]})
                    reply_text = str(result["message"].get("content", ""))
                    if reply_text:
                        words = reply_text.split(" ")
                        for idx in range(0, len(words), 4):
                            piece = " ".join(words[idx:idx + 4])
                            if idx > 0:
                                piece = " " + piece
                            _emit("message.delta", {"delta": piece})
                    _emit("done", result)
                elif path == "/v1/memories":
                    record = store.create_memory(body)
                    self._send_json(201, {"memory": record})
                elif path == "/v1/emergency-stop":
                    result = store.emergency_stop(str(body.get("reason", "Emergency stop triggered")))
                    self._send_json(200, result)
                elif path == "/v1/resume":
                    result = store.resume_system()
                    self._send_json(200, result)
                elif path == "/v1/shutdown":
                    self._send_json(200, {"shutting_down": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                elif path.startswith("/v1/tasks/") and path.endswith("/cancel"):
                    task_id = path.split("/")[3]
                    updated_task = store.cancel_task(task_id)
                    self._send_json(200, updated_task)
                elif path.startswith("/v1/approvals/") and path.endswith("/decide"):
                    grant_id = path.split("/")[3]
                    updated = store.decide_approval(grant_id, str(body.get("decision", "")))
                    self._send_json(200, {"approval": updated})
                else:
                    self._send_json(404, {"error": "Endpoint not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Malformed JSON payload"})

        def do_PATCH(self) -> None:
            if not self._authorize():
                return
            path = urlparse(self.path).path
            try:
                body = self._read_json()
                if path == "/v1/settings":
                    settings = store.update_settings(body)
                    self._send_json(200, {"settings": settings})
                elif path.startswith("/v1/memories/"):
                    mem_id = path.split("/")[3]
                    updated = store.update_memory(mem_id, body)
                    self._send_json(200, {"memory": updated})
                else:
                    self._send_json(404, {"error": "Endpoint not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})

        def do_DELETE(self) -> None:
            if not self._authorize():
                return
            path = urlparse(self.path).path
            if path.startswith("/v1/memories/"):
                mem_id = path.split("/")[3]
                if store.delete_memory(mem_id):
                    self._send_json(200, {"deleted": True, "id": mem_id})
                else:
                    self._send_json(404, {"error": f"Memory not found: {mem_id}"})
            else:
                self._send_json(404, {"error": "Endpoint not found"})

    return JarvisBridgeHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    token: Optional[str] = None,
    use_persistent_db: bool = True,
) -> Tuple[ThreadingHTTPServer, str, BridgeStore]:
    if not is_loopback_host(host):
        raise ValueError(f"Refusing non-loopback bind host: {host}")
    resolved_token = token or os.environ.get("JARVIS_BRIDGE_TOKEN") or secrets.token_hex(32)
    store = BridgeStore(use_persistent_db=use_persistent_db)
    # Create server first so ephemeral port 0 resolves to the real port
    server = ThreadingHTTPServer((host, port), BaseHTTPRequestHandler)
    actual_port = server.server_address[1]
    server.RequestHandlerClass = create_handler(store, resolved_token, actual_port)
    return server, resolved_token, store


def main() -> None:
    parser = argparse.ArgumentParser(description="JARVIS secured loopback desktop bridge")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on (default: 8765)")
    parser.add_argument("--no-persistent-db", action="store_true", help="Use in-memory state only")
    args = parser.parse_args()

    server, token, _store = create_server(
        host=args.host,
        port=args.port,
        use_persistent_db=not args.no_persistent_db,
    )
    actual_port = server.server_address[1]
    print(f"JARVIS local bridge listening on http://{args.host}:{actual_port}", flush=True)
    if not os.environ.get("JARVIS_BRIDGE_TOKEN"):
        # Only print session token when auto-generated interactively; never write to disk or logs.
        print(f"Session token (set in Desktop Settings): {token}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
