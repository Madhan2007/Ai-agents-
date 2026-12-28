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
    from jarvis.application.orchestrator import JARVISOrchestratorG4
    from jarvis.domain.contracts import (
        ISO8601,
        Memory as DomainMemory,
        Route,
        Task as DomainTask,
        TaskID,
        TaskStatus,
    )
    from jarvis.domain.sqlite_repo import TaskRepository, init_persistent_db
    from jarvis.infrastructure.agy_adapter import AGYAdapter
    from jarvis.infrastructure.opencode_adapter import OpenCodeAdapter
    HAS_JARVIS_BACKEND = True
except Exception:
    HAS_JARVIS_BACKEND = False
    JARVISOrchestratorG4 = None  # type: ignore[assignment,misc]
    DomainMemory = None  # type: ignore[assignment,misc]
    AGYAdapter = None  # type: ignore[assignment,misc]
    OpenCodeAdapter = None  # type: ignore[assignment,misc]

try:
    from jarvis.security.policy_broker import (
        ApprovalManager as BackendApprovalManager,
        AuditLogger as BackendAuditLogger,
    )
    HAS_POLICY_BROKER = True
except Exception:
    HAS_POLICY_BROKER = False

try:
    from jarvis_voice_services.orchestrator.session_controller import PushToTalkSessionController
    HAS_VOICE_CONTROLLER = True
except Exception:
    HAS_VOICE_CONTROLLER = False
    PushToTalkSessionController = None  # type: ignore[assignment,misc]

FORBIDDEN_VOICE_FIELDS = {"raw_audio", "pcm_bytes", "audio_bytes", "audio_base64", "audio_url", "remote_url", "url"}


def _reject_forbidden_voice_fields(payload: Dict[str, Any]) -> None:
    found = sorted(k for k in payload.keys() if k in FORBIDDEN_VOICE_FIELDS)
    if found:
        raise ValueError(f"Raw audio or remote URL fields are not permitted: {', '.join(found)}")


def _voice_http_status(result: Dict[str, Any]) -> int:
    if result.get("ok"):
        return 200
    code = str(result.get("error_code", "")).upper()
    if code in {
        "SESSION_BUSY",
        "MIC_SUSPENDED_DURING_TTS",
        "EMERGENCY_STOPPED",
        "NO_ACTIVE_CAPTURE",
        "NO_PENDING_REVIEW",
        "CANCELLED",
    }:
        return 409
    if code == "CAPTURE_STOP_TIMEOUT":
        return 504
    if code in {"CONFIG_INVALID", "EMPTY_TRANSCRIPT", "EMPTY_TEXT"}:
        return 400
    if code in {
        "VOICE_WORKER_UNAVAILABLE",
        "CAPTURE_UNAVAILABLE",
        "STT_UNAVAILABLE",
        "TTS_UNAVAILABLE",
        "DEVICE_UNAVAILABLE",
    }:
        return 503
    if code in {
        "CAPTURE_FAILED",
        "CAPTURE_EXCEPTION",
        "CAPTURE_NO_RESULT",
        "STT_FAILED",
        "STT_EXCEPTION",
        "TTS_FAILED",
        "TTS_EXCEPTION",
    }:
        return 502
    return 400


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


import asyncio


def _run_coro(coro: Any) -> Any:
    """Execute an async orchestrator coroutine synchronously inside a bridge request thread."""
    return asyncio.run(coro)


class BridgeStore:
    """SQLite + orchestrator-backed state for the local desktop bridge."""

    def __init__(
        self,
        use_persistent_db: bool = True,
        clock: Optional[Callable[[], str]] = None,
        orchestrator: Optional[Any] = None,
        db_path: Optional[str] = None,
        voice_controller: Optional[Any] = None,
        stop_latch_path: Optional[str] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._clock = clock or utc_now
        self._orchestrator = orchestrator
        self._repo = None
        self._memory_repo = None
        self._approval_repo = None
        self._audit_logger = None
        self._approval_manager = None
        self._voice_state = "idle"
        self._voice_init_error: Optional[str] = None
        self._stop_latch_path: Optional[str] = stop_latch_path or (
            os.environ.get("JARVIS_STOP_LATCH_PATH")
            or (
                os.path.join(os.path.expanduser("~"), ".jarvis", "emergency_stop.latch")
                if use_persistent_db
                else None
            )
        )
        self._reconciliation_required = False
        self._voice_controller = voice_controller
        if self._voice_controller is None and use_persistent_db:
            if not HAS_VOICE_CONTROLLER or PushToTalkSessionController is None:
                self._voice_init_error = "PushToTalkSessionController could not be imported"
            else:
                try:
                    self._voice_controller = PushToTalkSessionController()
                except Exception as exc:
                    self._voice_init_error = redact_text(str(exc)) or "Voice controller initialization failed"
                    self._voice_controller = None

        if self._orchestrator is None and HAS_JARVIS_BACKEND and JARVISOrchestratorG4 is not None:
            try:
                oc_adapter = OpenCodeAdapter() if (use_persistent_db and OpenCodeAdapter is not None) else None
                agy_adapter = AGYAdapter() if (use_persistent_db and AGYAdapter is not None) else None
                self._orchestrator = JARVISOrchestratorG4(
                    use_persistent_db=use_persistent_db,
                    db_path=db_path,
                    opencode_adapter=oc_adapter,
                    agy_adapter=agy_adapter,
                    clock=self._clock,
                )
            except Exception:
                self._orchestrator = None

        if self._orchestrator is not None:
            self._repo = getattr(self._orchestrator, "task_repo", None)
            self._memory_repo = getattr(self._orchestrator, "memory_repo", None)
            self._approval_repo = getattr(self._orchestrator, "approval_repo", None)
            self._audit_logger = getattr(self._orchestrator, "audit_logger", None)
            self._approval_manager = getattr(self._orchestrator, "approval_manager", None)
        elif HAS_POLICY_BROKER and use_persistent_db:
            try:
                self._audit_logger = BackendAuditLogger()
                self._approval_manager = BackendApprovalManager(audit_logger=self._audit_logger)
                self._approval_manager.set_policy_tier("R0")
            except Exception:
                self._audit_logger = None
                self._approval_manager = None

        self.emergency_stopped = False
        self.stop_reason: Optional[str] = None
        self.stop_at: Optional[str] = None
        self._load_stop_latch()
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
        self.memories: List[Dict[str, Any]] = []
        if self._memory_repo is not None:
            try:
                persisted = self._memory_repo.list_all()
                self.memories = [m.to_dict() for m in persisted]
            except Exception:
                self.memories = []
        if not self.memories:
            self.memories = [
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
        if self._voice_controller is not None:
            self._sync_voice_settings()
        if self._voice_init_error:
            self._append_log(
                "voice",
                "warning",
                "voice.init_failed",
                {"error": self._voice_init_error},
            )
        self._append_log(
            "system",
            "info",
            "bridge.started",
            {
                "backend_loaded": HAS_JARVIS_BACKEND,
                "orchestrator_connected": self._orchestrator is not None,
                "voice_worker_connected": self._voice_controller is not None,
            },
        )

    def _sync_voice_settings(self) -> None:
        ctrl = self._voice_controller
        if ctrl is None:
            return
        try:
            ctrl.set_muted(bool(self.settings.get("voice_muted", False)))
        except Exception as exc:
            self._append_log("voice", "warning", "voice.settings_sync_failed", {"error": redact_text(str(exc))})
        if self.emergency_stopped:
            try:
                ctrl.set_emergency_stopped(True, reason=self.stop_reason or "emergency_stop")
            except Exception as exc:
                self._append_log("voice", "warning", "voice.estop_sync_failed", {"error": redact_text(str(exc))})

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

    def _load_stop_latch(self) -> None:
        """Load durable emergency-stop latch; fail closed if env flag is set or latch file is corrupt."""
        env_stopped = os.environ.get("JARVIS_EMERGENCY_STOPPED", "").strip().lower() in {"1", "true", "yes"}
        if env_stopped:
            self.emergency_stopped = True
            self.stop_reason = os.environ.get("JARVIS_STOP_REASON") or "Emergency stop latched across restart"
            self.stop_at = self._clock()
            self._reconciliation_required = False
            self._persist_stop_latch(self.stop_reason, self.stop_at, self._reconciliation_required)
            return
        if not self._stop_latch_path or not os.path.exists(self._stop_latch_path):
            return
        try:
            with open(self._stop_latch_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if not isinstance(data, dict) or data.get("stopped") is not False:
                self.emergency_stopped = True
                self.stop_reason = (
                    redact_text(str(data.get("reason") or "Emergency stop latched on disk"))
                    if isinstance(data, dict)
                    else "Emergency stop latch unreadable (fail-closed)"
                )
                self.stop_at = str(data.get("stopped_at") or self._clock()) if isinstance(data, dict) else self._clock()
                self._reconciliation_required = (
                    bool(data.get("reconciliation_required", False)) if isinstance(data, dict) else True
                )
        except Exception:
            self.emergency_stopped = True
            self.stop_reason = "Emergency stop latch unreadable (fail-closed)"
            self.stop_at = self._clock()
            self._reconciliation_required = True

    def _persist_stop_latch(self, reason: str, stopped_at: str, reconciliation_required: bool) -> Optional[str]:
        if not self._stop_latch_path:
            return None
        try:
            parent = os.path.dirname(self._stop_latch_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp_path = f"{self._stop_latch_path}.tmp"
            payload = {
                "stopped": True,
                "reason": redact_text(reason),
                "stopped_at": stopped_at,
                "reconciliation_required": reconciliation_required,
            }
            with open(tmp_path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self._stop_latch_path)
            return None
        except Exception as exc:
            return redact_text(str(exc)) or "Failed to persist emergency stop latch"

    def _clear_stop_latch(self) -> Optional[str]:
        if not self._stop_latch_path:
            return None
        try:
            if os.path.exists(self._stop_latch_path):
                os.remove(self._stop_latch_path)
            return None
        except Exception as exc:
            return redact_text(str(exc)) or "Failed to remove emergency stop latch"

    def get_health(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "mode": "live",
                "backend_loaded": HAS_JARVIS_BACKEND,
                "policy_broker_loaded": HAS_POLICY_BROKER,
                "voice_worker_connected": self._voice_controller is not None,
                "voice_init_error": self._voice_init_error,
                "sqlite_connected": self._repo is not None,
                "emergency_stopped": self.emergency_stopped,
                "stop_reason": self.stop_reason,
                "reconciliation_required": self._reconciliation_required,
                "timestamp": self._clock(),
                "excluded_inputs": ["image", "camera", "video", "visual-screen"],
            }

    def get_preflight(self) -> Dict[str, Any]:
        with self._lock:
            aux_enabled = bool(self.settings.get("auxiliary_enabled", False))
        return run_preflight_checks(auxiliary_enabled=aux_enabled)

    def get_voice_status(self) -> Dict[str, Any]:
        with self._lock:
            controller = self._voice_controller
            muted = bool(self.settings.get("voice_muted", False))
            language = str(self.settings.get("voice_language", "en-US"))
            audio_device = str(self.settings.get("audio_device", "System Default Microphone"))
            tts_voice = str(self.settings.get("tts_voice", "Local System Voice (Generic)"))
            push_to_talk_key = str(self.settings.get("push_to_talk_key", "Space"))
            estopped = self.emergency_stopped
        if controller is not None:
            st = dict(controller.get_status())
            st["tts_voice"] = tts_voice
            st["push_to_talk_key"] = push_to_talk_key
            st["backend_connected"] = HAS_JARVIS_BACKEND
            st["voice_worker_connected"] = True
            return st
        init_err = self._voice_init_error
        return {
            "state": "error" if init_err else self._voice_state,
            "muted": muted,
            "emergency_stopped": estopped,
            "language": language,
            "audio_device": audio_device,
            "tts_voice": tts_voice,
            "push_to_talk_key": push_to_talk_key,
            "backend_connected": HAS_JARVIS_BACKEND,
            "voice_worker_connected": False,
            "microphone_active": False,
            "stt_ready": False,
            "tts_ready": False,
            "capture_ready": False,
            "text_fallback_ready": True,
            "pending_transcript": None,
            "review_required": False,
            "error_code": "VOICE_INIT_FAILED" if init_err else "VOICE_WORKER_UNAVAILABLE",
            "error_message": init_err,
            "excluded_inputs": ["image", "camera", "video", "visual-screen"],
            "note": (
                f"Voice controller initialization failed: {init_err}"
                if init_err
                else "Voice worker not attached; typed input remains fully operational."
            ),
        }

    def _require_voice_controller(self) -> Tuple[Optional[Any], Optional[Dict[str, Any]]]:
        with self._lock:
            ctrl = self._voice_controller
            init_err = self._voice_init_error
        if ctrl is None:
            return None, {
                "ok": False,
                "state": "error",
                "error_code": "VOICE_INIT_FAILED" if init_err else "VOICE_WORKER_UNAVAILABLE",
                "error_message": (
                    f"Local voice controller failed to initialize: {init_err}"
                    if init_err
                    else "Local voice session controller is not attached (no fixture or cloud fallback)."
                ),
            }
        return ctrl, None

    def get_voice_diagnostics(self) -> Tuple[int, Dict[str, Any]]:
        ctrl, err = self._require_voice_controller()
        if err is not None:
            return 503, err
        # Never probe the microphone from a read-only GET endpoint.
        return 200, ctrl.get_diagnostics(probe_microphone=False)

    def start_voice(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        _reject_forbidden_voice_fields(payload)
        ctrl, err = self._require_voice_controller()
        if err is not None:
            return 503, err

        device_id = payload.get("device_id")
        if device_id is not None:
            if not isinstance(device_id, str) or len(device_id) > 128:
                raise ValueError("device_id must be a string up to 128 characters")
        language = payload.get("language")
        if language is not None:
            if not isinstance(language, str) or len(language) > 32:
                raise ValueError("language must be a string up to 32 characters")
        max_duration = payload.get("max_duration_sec")
        if max_duration is not None:
            max_duration = float(max_duration)
            if not (0.5 <= max_duration <= 60.0):
                raise ValueError("max_duration_sec must be between 0.5 and 60.0")

        res = ctrl.start_capture(
            device_id=device_id,
            language=language,
            max_duration_sec=max_duration,
        )
        if res.get("error_message"):
            res = {**res, "error_message": redact_text(str(res["error_message"]))}
        self._append_log(
            "voice",
            "info" if res.get("ok") else "warning",
            "voice.capture_start" if res.get("ok") else "voice.capture_denied",
            {"ok": bool(res.get("ok")), "error_code": res.get("error_code"), "turn_id": res.get("turn_id")},
        )
        return _voice_http_status(res), res

    def stop_voice(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        _reject_forbidden_voice_fields(payload)
        ctrl, err = self._require_voice_controller()
        if err is not None:
            return 503, err

        timeout_sec = float(payload.get("timeout_sec", 15.0))
        if not (0.5 <= timeout_sec <= 30.0):
            raise ValueError("timeout_sec must be between 0.5 and 30.0")

        res = dict(ctrl.stop_capture_and_transcribe(timeout_sec=timeout_sec))
        if isinstance(res.get("transcript"), dict) and "text" in res["transcript"]:
            redacted_tr = dict(res["transcript"])
            redacted_tr["text"] = redact_text(str(redacted_tr["text"]))
            res["transcript"] = redacted_tr
        if res.get("error_message"):
            res["error_message"] = redact_text(str(res["error_message"]))
        self._append_log(
            "voice",
            "info" if res.get("ok") else "warning",
            "voice.capture_stop",
            {
                "ok": bool(res.get("ok")),
                "state": res.get("state"),
                "review_required": bool(res.get("review_required", False)),
                "error_code": res.get("error_code"),
                "turn_id": res.get("turn_id"),
            },
        )
        return _voice_http_status(res), res

    def review_voice(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        _reject_forbidden_voice_fields(payload)
        ctrl, err = self._require_voice_controller()
        if err is not None:
            return 503, err

        accepted = payload.get("accepted", True)
        if not isinstance(accepted, bool):
            raise ValueError("accepted must be a boolean")
        edited_text = payload.get("edited_text")
        if edited_text is not None:
            if not isinstance(edited_text, str) or len(edited_text) > 4096:
                raise ValueError("edited_text must be a string up to 4096 characters")
            edited_text = redact_text(edited_text)
        speak_reply = bool(payload.get("speak_reply", False))
        grant_id = str(payload["grant_id"]) if payload.get("grant_id") else None

        reviewed = ctrl.consume_review(edited_text=edited_text, accepted=accepted)
        if not reviewed.get("ok"):
            if reviewed.get("error_message"):
                reviewed = {**reviewed, "error_message": redact_text(str(reviewed["error_message"]))}
            return _voice_http_status(reviewed), reviewed
        if not reviewed.get("accepted"):
            self._append_log("voice", "info", "voice.review_rejected", {"turn_id": reviewed.get("turn_id")})
            return 200, reviewed

        final_text = str(reviewed.get("text", "")).strip()
        try:
            chat_res = self.handle_chat(final_text, source="voice", grant_id=grant_id)
        except Exception:
            ctrl.finish_processing()
            raise

        tts_out: Optional[Dict[str, Any]] = None
        reply_text = str(chat_res.get("message", {}).get("content", "")).strip()
        if speak_reply and reply_text and not self.emergency_stopped:
            tts_out = ctrl.speak(reply_text)
        else:
            ctrl.finish_processing()

        response: Dict[str, Any] = {
            "ok": True,
            "accepted": True,
            "turn_id": reviewed.get("turn_id"),
            "state": ctrl.get_status().get("state", "idle"),
            "edited": bool(reviewed.get("edited", False)),
            "chat": chat_res,
        }
        if tts_out is not None:
            response["tts"] = tts_out
        return 200, response

    def speak_voice(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        _reject_forbidden_voice_fields(payload)
        ctrl, err = self._require_voice_controller()
        if err is not None:
            return 503, err

        text = payload.get("text", "")
        if not isinstance(text, str) or len(text) > 4096:
            raise ValueError("text must be a string up to 4096 characters")
        voice_id = payload.get("voice_id")
        if voice_id is not None and (not isinstance(voice_id, str) or len(voice_id) > 128):
            raise ValueError("voice_id must be a string up to 128 characters")
        rate_wpm = payload.get("rate_wpm")
        if rate_wpm is not None:
            rate_wpm = int(rate_wpm)
            if not (80 <= rate_wpm <= 400):
                raise ValueError("rate_wpm must be between 80 and 400")
        volume = payload.get("volume")
        if volume is not None:
            volume = float(volume)
            if not (0.0 <= volume <= 1.0):
                raise ValueError("volume must be between 0.0 and 1.0")

        res = ctrl.speak(
            redact_text(text),
            voice_id=voice_id,
            rate_wpm=rate_wpm,
            volume=volume,
        )
        if res.get("error_message"):
            res = {**res, "error_message": redact_text(str(res["error_message"]))}
        return _voice_http_status(res), res

    def stop_speaking_voice(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        ctrl, err = self._require_voice_controller()
        if err is not None:
            return 503, err
        reason = redact_text(str(payload.get("reason", "tts_interrupted"))[:128])
        ctrl.stop_speaking(reason=reason)
        return 200, self.get_voice_status()

    def cancel_voice(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        ctrl, err = self._require_voice_controller()
        if err is not None:
            return 503, err
        reason = redact_text(str(payload.get("reason", "user_cancelled"))[:128])
        clear_review = payload.get("clear_review", True)
        if not isinstance(clear_review, bool):
            raise ValueError("clear_review must be a boolean")
        ctrl.cancel(reason=reason, clear_review=clear_review)
        return 200, self.get_voice_status()

    def get_tray_state(self) -> Dict[str, Any]:
        with self._lock:
            pending = sum(1 for a in self.approvals if not a.get("consumed_at") and a.get("decision") == "pending")
            active = sum(
                1 for t in self.tasks
                if t["status"] in {"RECEIVED", "ROUTED", "WAITING_APPROVAL", "RUNNING", "VERIFYING"}
            )
            voice_state = self._voice_controller.get_status()["state"] if self._voice_controller is not None else self._voice_state
            mic_active = (
                bool(self._voice_controller.get_status().get("microphone_active", False))
                if self._voice_controller is not None
                else voice_state == "listening"
            )
            return {
                "voice_state": voice_state,
                "tooltip": (
                    "JARVIS — Emergency Stop Active"
                    if self.emergency_stopped
                    else f"JARVIS — Local Ready ({active} active, {pending} approval)"
                ),
                "microphone_active": mic_active,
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
        if self._orchestrator is not None and hasattr(self._orchestrator, "get_engines_status"):
            return self._orchestrator.get_engines_status()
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
        if self._orchestrator is not None and hasattr(self._orchestrator, "get_quotas_status"):
            return self._orchestrator.get_quotas_status()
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

    def handle_chat(
        self,
        text: str,
        source: str = "typed",
        grant_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean = redact_text(text.strip())
        if not clean:
            raise ValueError("Message text must not be empty")
        if source not in {"typed", "voice"}:
            raise ValueError("Only 'typed' and 'voice' input sources are permitted")

        with self._lock:
            now = self._clock()
            # "stop" bypasses routing immediately and still returns ChatDispatchResult shape
            if clean.lower() in {"stop", "emergency stop", "cancel all"}:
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
                stop_result = self.emergency_stop("User issued stop command")
                cancelled_count = int(stop_result.get("cancelled_tasks", 0))
                assistant_msg = {
                    "id": f"msg-{uuid.uuid4().hex[:10]}",
                    "role": "assistant",
                    "content": (
                        f"Emergency stop activated ({cancelled_count} active task(s) cancelled). "
                        "Resume the system before submitting new requests."
                    ),
                    "route": "local",
                    "status": "CANCELLED",
                    "timestamp": self._clock(),
                    "source": "typed",
                }
                self.messages.append(assistant_msg)
                return {
                    "user_message": user_msg,
                    "message": assistant_msg,
                    "task": None,
                    **stop_result,
                }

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
            if self._orchestrator is None:
                reply = (
                    "JARVIS backend modules could not be loaded. Refusing to bypass policy enforcement "
                    "or fabricate local execution results."
                )
                route_value = "local"
                cmd_status = "UNAVAILABLE"
                task_status = "FAILED"
                policy_tier = "R0"
                elapsed_ms = 0.0
                steps = [
                    {"label": "Received", "status": "done", "timestamp": now},
                    {"label": "Policy check", "status": "denied", "timestamp": now},
                    {"label": "Verified", "status": "failed", "timestamp": now},
                ]
            else:
                outcome = _run_coro(
                    self._orchestrator.process_request_g4(
                        clean,
                        source=source,
                        task_id=task_id,
                        session_id="desktop-session-local",
                        grant_id=grant_id,
                        memory_count=len(self.memories),
                        task_count=len(self.tasks),
                    )
                )
                reply = redact_text(str(outcome.get("output", "")))
                route_value = str(outcome.get("route", "local"))
                cmd_status = str(outcome.get("command_status", "FAILED"))
                task_status = str(outcome.get("task_status", "FAILED"))
                policy_tier = str(outcome.get("policy_tier", "R0"))
                elapsed_ms = float(outcome.get("execution_time_ms", 0.0))
                steps = list(outcome.get("steps", []))

                if outcome.get("created_note"):
                    note_text = str(outcome["created_note"])
                    self._persist_memory_record(
                        kind="note",
                        content=note_text,
                        sensitivity="internal",
                        expires_at=None,
                    )
                if outcome.get("approval_request"):
                    approval_req = dict(outcome["approval_request"])
                    self.approvals.insert(0, approval_req)
                    self._append_log(
                        "security",
                        "warning",
                        "approval.requested",
                        {"grant_id": approval_req.get("grant_id"), "effect_id": approval_req.get("effect_id")},
                        task_id=task_id,
                    )

            task = {
                "id": task_id,
                "session_id": "desktop-session-local",
                "request_ref": clean[:120],
                "source": source,
                "status": task_status,
                "route": route_value,
                "policy_tier": policy_tier,
                "priority": 1,
                "outcome": cmd_status,
                "created_at": now,
                "updated_at": self._clock(),
                "version": 2,
                "steps": steps,
                "elapsed_ms": elapsed_ms,
                "summary": reply,
            }
            self.tasks.insert(0, task)

            assistant_msg = {
                "id": f"msg-{uuid.uuid4().hex[:10]}",
                "role": "assistant",
                "content": reply,
                "route": route_value,
                "status": cmd_status,
                "task_id": task_id,
                "elapsed_ms": elapsed_ms,
                "timestamp": self._clock(),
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

    def _persist_memory_record(
        self,
        *,
        kind: str,
        content: str,
        sensitivity: str,
        expires_at: Optional[str],
    ) -> Dict[str, Any]:
        now = self._clock()
        mem_id = f"mem-{uuid.uuid4().hex[:8]}"
        record = {
            "id": mem_id,
            "kind": kind,
            "content": content,
            "provenance": "user",
            "trust": "high",
            "sensitivity": sensitivity,
            "created_at": now,
            "updated_at": now,
            "expires_at": expires_at or None,
        }
        if self._memory_repo is not None and DomainMemory is not None:
            try:
                self._memory_repo.save(
                    DomainMemory(
                        id=TaskID(mem_id),
                        kind=kind,  # type: ignore[arg-type]
                        content=content,
                        provenance="user",
                        trust="high",
                        sensitivity=sensitivity,  # type: ignore[arg-type]
                        created_at=ISO8601(now),
                        updated_at=ISO8601(now),
                        expires_at=ISO8601(expires_at) if expires_at else None,
                    )
                )
            except Exception:
                pass
        self.memories.insert(0, record)
        return record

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
            record = self._persist_memory_record(
                kind=kind,
                content=content,
                sensitivity=sensitivity,
                expires_at=payload.get("expires_at") or None,
            )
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
                    if self._memory_repo is not None and DomainMemory is not None:
                        try:
                            self._memory_repo.save(
                                DomainMemory(
                                    id=TaskID(mem_id),
                                    kind=item["kind"],
                                    content=item["content"],
                                    provenance=item["provenance"],
                                    trust=item["trust"],
                                    sensitivity=item["sensitivity"],
                                    created_at=ISO8601(item["created_at"]),
                                    updated_at=ISO8601(item["updated_at"]),
                                    expires_at=ISO8601(item["expires_at"]) if item["expires_at"] else None,
                                )
                            )
                        except Exception:
                            pass
                    self._append_log("memory", "info", "memory.updated", {"memory_id": mem_id})
                    return dict(item)
        raise KeyError(f"Memory not found: {mem_id}")

    def delete_memory(self, mem_id: str) -> bool:
        with self._lock:
            before = len(self.memories)
            self.memories = [m for m in self.memories if m["id"] != mem_id]
            if len(self.memories) < before:
                if self._memory_repo is not None:
                    try:
                        self._memory_repo.delete(mem_id)
                    except Exception:
                        pass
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
                    if self._orchestrator is not None and hasattr(self._orchestrator, "cancel_task"):
                        try:
                            self._orchestrator.cancel_task(task_id, reason="desktop_ui_request")
                        except Exception:
                            pass
                    else:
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
                    task_id = str(item.get("task_id", ""))
                    effect_id = str(item.get("effect_id", ""))
                    scope = str(item.get("scope", ""))
                    now = self._clock()
                    # Delegate approval/denial enforcement to the real JARVIS backend ApprovalManager.
                    if decision == "approve":
                        if self._approval_manager is None:
                            raise ValueError(
                                "Real JARVIS policy broker is unavailable; refusing to approve without backend authorization."
                            )
                        executed_args = item.get("args")
                        if executed_args is None and item.get("args_preview"):
                            try:
                                parsed = json.loads(str(item["args_preview"]))
                                executed_args = parsed if isinstance(parsed, dict) else {}
                            except (ValueError, TypeError):
                                executed_args = {}
                        if not isinstance(executed_args, dict):
                            executed_args = {}
                        if self._orchestrator is not None and hasattr(self._orchestrator, "execute_approved_action"):
                            exec_res = _run_coro(
                                self._orchestrator.execute_approved_action(
                                    task_id=task_id,
                                    grant_id=grant_id,
                                    effect_id=effect_id,
                                    executed_args=executed_args,
                                    scope=scope,
                                )
                            )
                            if not exec_res.get("ok"):
                                raise ValueError(f"Policy broker rejected grant: {exec_res.get('error', 'denied')}")
                            item["execution_output"] = redact_text(str(exec_res.get("output", "")))
                            item["executed"] = True
                            self._update_task_after_approval(task_id, "COMPLETED", "OK", item["execution_output"], now)
                            self.messages.append({
                                "id": f"msg-{uuid.uuid4().hex[:10]}",
                                "role": "assistant",
                                "content": item["execution_output"],
                                "route": "local",
                                "status": "OK",
                                "task_id": task_id,
                                "timestamp": now,
                                "source": "typed",
                            })
                        else:
                            ok, msg = self._approval_manager.consume_grant(grant_id, task_id)
                            if not ok:
                                raise ValueError(f"Policy broker rejected grant: {msg}")
                    elif self._orchestrator is not None and hasattr(self._orchestrator, "decide_approval"):
                        self._orchestrator.decide_approval(grant_id, task_id, "deny")
                        self._update_task_after_approval(
                            task_id, "FAILED", "DENIED", "Approval denied by user. Action was not executed.", now
                        )
                    elif self._approval_manager is not None:
                        self._approval_manager.revoke_grant(grant_id, task_id)
                    item["decision"] = decision
                    item["consumed_at"] = now
                    self._append_log(
                        "security",
                        "warning" if decision == "approve" else "info",
                        f"approval.{decision}",
                        {"grant_id": grant_id, "effect_id": effect_id, "executed": bool(item.get("executed", False))},
                        task_id=task_id,
                    )
                    return dict(item)
        raise KeyError(f"Approval grant not found: {grant_id}")

    def _update_task_after_approval(
        self, task_id: str, new_status: str, outcome: str, summary: str, now: str
    ) -> None:
        for task in self.tasks:
            if task["id"] == task_id:
                task["status"] = new_status
                task["outcome"] = outcome
                task["updated_at"] = now
                task["version"] = int(task.get("version", 1)) + 1
                task["summary"] = summary
                steps = [
                    {**s, "status": "done" if new_status == "COMPLETED" else "denied", "timestamp": now}
                    if s.get("status") == "active"
                    else s
                    for s in task.get("steps", [])
                ]
                steps.append({
                    "label": "Verified",
                    "status": "done" if new_status == "COMPLETED" else "failed",
                    "timestamp": now,
                })
                task["steps"] = steps
                return

    def update_settings(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        allowed_keys = set(self.settings.keys())
        with self._lock:
            if "paid_budget_usd" in patch:
                num = float(patch["paid_budget_usd"])
                if num < 0:
                    raise ValueError("Paid budget cannot be negative")
                if num > 0 and not (patch.get("paid_overage_consent") or self.settings.get("paid_overage_consent")):
                    raise ValueError("Paid overage requires explicit owner consent")
            for key, value in patch.items():
                if key not in allowed_keys:
                    continue
                if key == "paid_budget_usd":
                    self.settings[key] = float(value)
                else:
                    self.settings[key] = value
            if self._orchestrator is not None:
                if "default_policy_tier" in patch:
                    self._orchestrator.set_policy_tier(str(self.settings["default_policy_tier"]))
                if "opencode_enabled" in patch or "agy_backup_enabled" in patch:
                    self._orchestrator.set_engine_flags(
                        opencode_enabled=bool(self.settings["opencode_enabled"]),
                        agy_backup_enabled=bool(self.settings["agy_backup_enabled"]),
                    )
                if any(
                    k in patch
                    for k in ("auxiliary_enabled", "reserve_margin_percent", "paid_overage_consent", "paid_budget_usd")
                ):
                    self._orchestrator.configure_auxiliary(
                        enabled=bool(self.settings["auxiliary_enabled"]),
                        reserve_margin_percent=int(self.settings["reserve_margin_percent"]),
                        paid_overage_consent=bool(self.settings["paid_overage_consent"]),
                        paid_budget_usd=float(self.settings["paid_budget_usd"]),
                    )
            if self._voice_controller is not None and "voice_muted" in patch:
                try:
                    self._voice_controller.set_muted(bool(self.settings["voice_muted"]))
                except Exception:
                    pass
            self._append_log("settings", "info", "settings.updated", {"keys": sorted(k for k in patch if k in allowed_keys)})
            return dict(self.settings)

    def emergency_stop(self, reason: str = "Emergency stop triggered from desktop UI") -> Dict[str, Any]:
        with self._lock:
            now = self._clock()
            safe_reason = redact_text(reason)
            self.emergency_stopped = True
            self.stop_reason = safe_reason
            self.stop_at = now
            errors: List[str] = []

            if self._voice_controller is not None:
                try:
                    self._voice_controller.set_emergency_stopped(True, reason=safe_reason)
                except Exception as exc:
                    errors.append(f"voice_controller: {redact_text(str(exc))}")

            if self._orchestrator is not None and hasattr(self._orchestrator, "emergency_stop"):
                try:
                    self._orchestrator.emergency_stop(safe_reason)
                except Exception as exc:
                    errors.append(f"orchestrator: {redact_text(str(exc))}")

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

            reconciliation_required = bool(errors)
            persist_err = self._persist_stop_latch(safe_reason, now, reconciliation_required)
            if persist_err:
                errors.append(f"latch_persist: {persist_err}")
                reconciliation_required = True
            self._reconciliation_required = reconciliation_required

            detail: Dict[str, Any] = {
                "reason": safe_reason,
                "cancelled_tasks": cancelled_count,
                "reconciliation_required": reconciliation_required,
            }
            if errors:
                detail["errors"] = "; ".join(errors)
            self._append_log("security", "error", "system.emergency_stop", detail)

            result: Dict[str, Any] = {
                "stopped": True,
                "reason": safe_reason,
                "stopped_at": now,
                "cancelled_tasks": cancelled_count,
                "reconciliation_required": reconciliation_required,
            }
            if errors:
                result["error"] = "; ".join(errors)
            return result

    def resume_system(self) -> Dict[str, Any]:
        with self._lock:
            errors: List[str] = []
            if self._voice_controller is not None:
                try:
                    self._voice_controller.set_emergency_stopped(False)
                except Exception as exc:
                    errors.append(f"voice_controller: {redact_text(str(exc))}")
            if self._orchestrator is not None and hasattr(self._orchestrator, "resume"):
                try:
                    self._orchestrator.resume()
                except Exception as exc:
                    errors.append(f"orchestrator: {redact_text(str(exc))}")

            if errors:
                self.emergency_stopped = True
                self._reconciliation_required = True
                msg = f"Resume blocked (stop remains latched): {'; '.join(errors)}"
                self._append_log("security", "error", "system.resume_failed", {"error": msg})
                raise RuntimeError(msg)

            clear_err = self._clear_stop_latch()
            if clear_err:
                self.emergency_stopped = True
                self._reconciliation_required = True
                msg = f"Resume blocked (failed to clear stop latch): {clear_err}"
                self._append_log("security", "error", "system.resume_failed", {"error": msg})
                raise RuntimeError(msg)

            self.emergency_stopped = False
            self.stop_reason = None
            self.stop_at = None
            self._reconciliation_required = False
            self._append_log("security", "info", "system.resumed", {})
            return {"stopped": False, "resumed_at": self._clock()}

    def close(self) -> None:
        """Close voice controller and underlying orchestrator/repository SQLite connections cleanly."""
        with self._lock:
            if self._voice_controller is not None:
                try:
                    self._voice_controller.cancel(reason="bridge_shutdown")
                except Exception:
                    pass
            if self._orchestrator is not None and hasattr(self._orchestrator, "close"):
                self._orchestrator.close()
                return
            for repo in (self._repo, self._memory_repo, self._approval_repo):
                if repo is not None and hasattr(repo, "close"):
                    repo.close()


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
            elif path == "/v1/voice/diagnostics":
                code, payload = store.get_voice_diagnostics()
                self._send_json(code, payload)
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
                    raw_grant = body.get("grant_id")
                    if raw_grant is not None and (not isinstance(raw_grant, str) or len(raw_grant) > 128):
                        raise ValueError("grant_id must be a string up to 128 characters")
                    clean_grant = raw_grant.strip() if isinstance(raw_grant, str) and raw_grant.strip() else None
                    result = store.handle_chat(
                        str(body.get("text", "")),
                        str(body.get("source", "typed")),
                        grant_id=clean_grant,
                    )
                    self._send_json(200, result)
                elif path == "/v1/chat/stream":
                    raw_grant = body.get("grant_id")
                    if raw_grant is not None and (not isinstance(raw_grant, str) or len(raw_grant) > 128):
                        raise ValueError("grant_id must be a string up to 128 characters")
                    clean_grant = raw_grant.strip() if isinstance(raw_grant, str) and raw_grant.strip() else None
                    result = store.handle_chat(
                        str(body.get("text", "")),
                        str(body.get("source", "typed")),
                        grant_id=clean_grant,
                    )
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
                elif path == "/v1/voice/start":
                    code, payload = store.start_voice(body)
                    self._send_json(code, payload)
                elif path == "/v1/voice/stop":
                    code, payload = store.stop_voice(body)
                    self._send_json(code, payload)
                elif path == "/v1/voice/review":
                    code, payload = store.review_voice(body)
                    self._send_json(code, payload)
                elif path == "/v1/voice/speak":
                    code, payload = store.speak_voice(body)
                    self._send_json(code, payload)
                elif path == "/v1/voice/speak/stop":
                    code, payload = store.stop_speaking_voice(body)
                    self._send_json(code, payload)
                elif path == "/v1/voice/cancel":
                    code, payload = store.cancel_voice(body)
                    self._send_json(code, payload)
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
            except RuntimeError as exc:
                self._send_json(500, {"error": redact_text(str(exc)), "stopped": store.emergency_stopped})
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
    orchestrator: Optional[Any] = None,
    db_path: Optional[str] = None,
    voice_controller: Optional[Any] = None,
    stop_latch_path: Optional[str] = None,
) -> Tuple[ThreadingHTTPServer, str, BridgeStore]:
    if not is_loopback_host(host):
        raise ValueError(f"Refusing non-loopback bind host: {host}")
    resolved_token = token or os.environ.get("JARVIS_BRIDGE_TOKEN") or secrets.token_hex(32)
    store = BridgeStore(
        use_persistent_db=use_persistent_db,
        orchestrator=orchestrator,
        db_path=db_path,
        voice_controller=voice_controller,
        stop_latch_path=stop_latch_path,
    )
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
