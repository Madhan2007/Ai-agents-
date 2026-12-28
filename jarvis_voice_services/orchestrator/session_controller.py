"""Two-phase push-to-talk session controller for HTTP bridge and Desktop UI integration.

Maps directly to the safe, explicit user-triggered desktop voice lifecycle:
    IDLE
      -> start_capture()                 -> LISTENING
      -> stop_capture_and_transcribe()   -> TRANSCRIBING -> REVIEW (or IDLE on no speech)
      -> consume_review(edited_text)     -> PROCESSING  (caller dispatches to JARVIS Core)
      -> speak(reply_text) [optional]    -> SPEAKING -> IDLE (interruptible via stop_speaking/cancel)

Design & safety invariants:
- Never opens the microphone on initialization or status/diagnostics calls.
- Never silently substitutes Fake* providers or paid cloud fallbacks.
- Raw PCM audio is transient in memory and cleared immediately in finally.
- Transcripts ALWAYS stop at REVIEW for explicit user confirmation/editing
  before the bridge dispatches to Core (voice is never authorization for R2/R3).
- Fail-closed on emergency stop, busy session, active TTS playback, missing
  device/runtime/model, or invalid configuration.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, Optional

from ..audio.capture import create_audio_capture
from ..audio.devices import AudioDeviceManager
from ..config import VoiceDesktopConfig, validate_config
from ..contracts import (
    AudioCaptureProtocol,
    AudioCaptureResult,
    STTProviderProtocol,
    TranscriptResult,
    TTSProviderProtocol,
    TTSRequest,
    new_id,
    utc_now_iso,
)
from ..diagnostics.service import DiagnosticsService
from ..stt.base import create_stt_provider
from ..stt.integrity import verify_model_integrity
from ..tts.base import create_tts_provider

logger = logging.getLogger(__name__)

# Matches desktop/src/types/jarvis.ts VoiceState (lowercase wire convention of bridge).
VALID_SESSION_STATES = (
    "idle",
    "listening",
    "transcribing",
    "review",
    "processing",
    "speaking",
    "cancelled",
    "error",
)


class PushToTalkSessionController:
    """Thread-safe controller coordinating explicit push-to-talk voice turns.

    Suitable for embedding inside ``jarvis_desktop_bridge/server.py`` (or any
    local loopback worker) without changing ``VoicePipelineOrchestrator``.
    """

    def __init__(
        self,
        *,
        config: Optional[VoiceDesktopConfig] = None,
        capture: Optional[AudioCaptureProtocol] = None,
        stt: Optional[STTProviderProtocol] = None,
        tts: Optional[TTSProviderProtocol] = None,
        device_manager: Optional[AudioDeviceManager] = None,
        diagnostics: Optional[DiagnosticsService] = None,
    ) -> None:
        self.config = config or VoiceDesktopConfig()
        self.device_manager = device_manager
        self.capture: AudioCaptureProtocol = capture or create_audio_capture(
            self.config.audio, device_manager=device_manager
        )
        self.stt: STTProviderProtocol = stt or create_stt_provider(self.config.stt)
        self.tts: TTSProviderProtocol = tts or create_tts_provider(self.config.tts)
        self._diagnostics = diagnostics

        self._lock = threading.RLock()
        self._state: str = "idle"
        self._turn_id: Optional[str] = None
        self._active_device_id: Optional[str] = None
        self._active_language: Optional[str] = None
        self._capture_thread: Optional[threading.Thread] = None
        self._capture_result: Optional[AudioCaptureResult] = None
        self._capture_stop_event = threading.Event()
        self._cancel_event = threading.Event()
        self._tts_cancel_event = threading.Event()
        self._tts_call_id: Optional[str] = None
        self._pending_transcript: Optional[TranscriptResult] = None
        self._last_error_code: Optional[str] = None
        self._last_error_message: Optional[str] = None
        self._last_tts_end_monotonic: float = 0.0
        self._emergency_stopped: bool = False
        self._emergency_reason: Optional[str] = None
        self._updated_at: str = utc_now_iso()

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def _set_state(
        self,
        new_state: str,
        *,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> None:
        if new_state not in VALID_SESSION_STATES:
            raise ValueError(f"Unsupported voice session state: {new_state}")
        self._state = new_state
        self._last_error_code = error_code
        self._last_error_message = error_message
        self._updated_at = utc_now_iso()

    def _in_feedback_cooldown(self) -> bool:
        cooldown_sec = self.config.orchestrator.feedback_cooldown_ms / 1000.0
        if cooldown_sec <= 0 or self._last_tts_end_monotonic <= 0:
            return False
        return (time.monotonic() - self._last_tts_end_monotonic) < cooldown_sec

    def _stt_available(self) -> bool:
        try:
            return bool(self.stt.is_available())
        except Exception:
            return False

    def _check_stt_readiness(self) -> tuple[bool, Optional[str], Optional[str]]:
        """Check local STT runtime and (for whisper_cpp) model presence/size without probing mic."""
        if not self._stt_available():
            return (
                False,
                "STT_UNAVAILABLE",
                "Local STT runtime is unavailable (no paid/cloud fallback permitted).",
            )
        if self._stt_backend_name() == "whisper_cpp" and not bool(getattr(self.stt, "is_loaded", False)):
            model_id = str(self._stt_model_id() or self.config.stt.model_id)
            stt_cfg = getattr(self.stt, "config", None)
            explicit_path = getattr(stt_cfg, "model_path", None)
            if explicit_path is None:
                explicit_path = self.config.stt.model_path
            integrity = verify_model_integrity(
                model_id,
                explicit_path=explicit_path,
                compute_hash=False,
            )
            if not integrity.ok:
                detail = integrity.error or (
                    f"Local STT model '{model_id}' is missing or invalid ({integrity.status})."
                )
                return False, "MODEL_NOT_READY", detail
        return True, None, None

    def _tts_available(self) -> bool:
        try:
            return bool(self.tts.is_available())
        except Exception:
            return False

    def _capture_available(self) -> bool:
        checker = getattr(self.capture, "is_available", None)
        if not callable(checker):
            return True
        try:
            return bool(checker())
        except Exception:
            return False

    def _stt_backend_name(self) -> Optional[str]:
        return getattr(self.stt, "backend_name", None)

    def _stt_model_id(self) -> Optional[str]:
        return getattr(self.stt, "model_id", None)

    def _tts_backend_name(self) -> Optional[str]:
        return getattr(self.tts, "backend_name", None)

    def get_status(self) -> Dict[str, Any]:
        """Return JSON-serializable status snapshot without opening the microphone."""
        with self._lock:
            pending = self._pending_transcript.to_dict() if self._pending_transcript else None
            stt_ready, _stt_err_code, stt_err_msg = self._check_stt_readiness()
            return {
                "state": self._state,
                "session_id": self.config.orchestrator.session_id,
                "turn_id": self._turn_id,
                "microphone_active": self._state == "listening",
                "muted": bool(self.config.tts.muted),
                "emergency_stopped": self._emergency_stopped,
                "language": self._active_language or self.config.stt.language,
                "audio_device": self._active_device_id or self.config.audio.input_device_id or "default_physical",
                "active_stt_backend": self._stt_backend_name(),
                "stt_model_id": self._stt_model_id(),
                "stt_ready": stt_ready,
                "stt_error": stt_err_msg,
                "active_tts_backend": self._tts_backend_name(),
                "tts_ready": self._tts_available(),
                "capture_ready": self._capture_available(),
                "text_fallback_ready": True,
                "pending_transcript": pending,
                "review_required": self._state == "review" and pending is not None,
                "error_code": self._last_error_code,
                "error_message": self._last_error_message,
                "updated_at": self._updated_at,
                "excluded_inputs": ["image", "camera", "video", "visual-screen"],
            }

    def get_diagnostics(self, *, probe_microphone: bool = False) -> Dict[str, Any]:
        """Return typed diagnostics snapshot (never probes microphone unless explicitly True)."""
        svc = self._diagnostics or DiagnosticsService(
            self.config,
            device_manager=self.device_manager,
            stt_provider=self.stt,
            tts_provider=self.tts,
        )
        return svc.collect_snapshot(probe_microphone=probe_microphone).to_dict()

    def set_emergency_stopped(self, stopped: bool, reason: str = "emergency_stop") -> Dict[str, Any]:
        """Engage or clear emergency stop. Engaging immediately halts capture, STT, and TTS."""
        with self._lock:
            self._emergency_stopped = bool(stopped)
            self._emergency_reason = reason if stopped else None
        if stopped:
            return self.cancel(reason=reason, clear_review=True)
        with self._lock:
            if self._state in ("cancelled", "error"):
                self._set_state("idle")
            return self.get_status()

    def set_muted(self, muted: bool) -> Dict[str, Any]:
        """Update TTS mute setting; interrupts active playback when muting."""
        self.config.tts.muted = bool(muted)
        if muted:
            self.stop_speaking(reason="muted")
        return self.get_status()

    def start_capture(
        self,
        *,
        device_id: Optional[str] = None,
        language: Optional[str] = None,
        max_duration_sec: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Begin an explicit user-triggered push-to-talk capture session.

        Returns immediately once capture starts on a background worker thread.
        Fails closed if emergency stop is active, another turn is active, TTS
        is speaking, configuration is invalid, or local runtimes are missing.
        """
        with self._lock:
            if self._emergency_stopped:
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "EMERGENCY_STOPPED",
                    "error_message": f"Emergency stop is active ({self._emergency_reason or 'stopped'}).",
                }
            if self._state == "speaking" and self.config.orchestrator.suspend_mic_during_tts:
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "MIC_SUSPENDED_DURING_TTS",
                    "error_message": "Microphone suspended while TTS is speaking to prevent feedback loops.",
                }
            if self._state in ("listening", "transcribing", "processing"):
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "SESSION_BUSY",
                    "error_message": f"Another voice session step is active ({self._state}).",
                }
            if self._in_feedback_cooldown():
                remaining = (self.config.orchestrator.feedback_cooldown_ms / 1000.0) - (
                    time.monotonic() - self._last_tts_end_monotonic
                )
                if remaining > 0:
                    time.sleep(min(remaining, 0.5))

            cfg_errors = validate_config(self.config)
            if cfg_errors:
                msg = "; ".join(cfg_errors)
                self._set_state("error", error_code="CONFIG_INVALID", error_message=msg)
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "CONFIG_INVALID",
                    "error_message": msg,
                }
            if not self._capture_available():
                msg = "Local audio capture backend is unavailable."
                self._set_state("error", error_code="CAPTURE_UNAVAILABLE", error_message=msg)
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "CAPTURE_UNAVAILABLE",
                    "error_message": msg,
                }
            stt_ready, stt_err_code, stt_err_msg = self._check_stt_readiness()
            if not stt_ready:
                code = stt_err_code or "STT_UNAVAILABLE"
                msg = stt_err_msg or "Local STT runtime is unavailable (no paid/cloud fallback permitted)."
                self._set_state("error", error_code=code, error_message=msg)
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": code,
                    "error_message": msg,
                }

            requested_device = device_id if device_id is not None else self.config.audio.input_device_id
            if self.device_manager is not None:
                resolved, dev_err = self.device_manager.resolve_input(requested_device)
                if dev_err or resolved is None:
                    msg = dev_err or "No microphone input device available."
                    self._set_state("error", error_code="DEVICE_UNAVAILABLE", error_message=msg)
                    return {
                        "ok": False,
                        "state": self._state,
                        "error_code": "DEVICE_UNAVAILABLE",
                        "error_message": msg,
                    }
                resolved_device_id: Optional[str] = resolved.device_id
            else:
                resolved_device_id = requested_device

            self._turn_id = new_id("vturn")
            self._active_device_id = resolved_device_id
            self._active_language = language or self.config.stt.language
            self._pending_transcript = None
            self._capture_result = None
            # Per-turn events guarantee a late cancelled turn can never see a
            # newer turn's cleared events or overwrite its state/transcript.
            turn_stop_event = threading.Event()
            turn_cancel_event = threading.Event()
            self._capture_stop_event = turn_stop_event
            self._cancel_event = turn_cancel_event
            duration_limit = float(max_duration_sec or self.config.audio.recording_timeout_sec)
            self._set_state("listening")
            turn_id = self._turn_id

            def _worker() -> None:
                try:
                    result = self.capture.capture(
                        device_id=resolved_device_id,
                        max_duration_sec=duration_limit,
                        stop_event=turn_stop_event,
                    )
                except Exception as exc:
                    result = AudioCaptureResult(
                        success=False,
                        device_id=resolved_device_id,
                        stopped_reason="error",
                        error_code="CAPTURE_EXCEPTION",
                        error_message=str(exc),
                    )
                with self._lock:
                    if self._turn_id == turn_id and not turn_cancel_event.is_set():
                        self._capture_result = result

            thread = threading.Thread(
                target=_worker,
                name=f"jarvis-ptt-{turn_id}",
                daemon=True,
            )
            self._capture_thread = thread
            thread.start()

            return {
                "ok": True,
                "state": "listening",
                "turn_id": turn_id,
                "device_id": resolved_device_id,
                "language": self._active_language,
            }

    def stop_capture_and_transcribe(self, *, timeout_sec: float = 15.0) -> Dict[str, Any]:
        """Stop active capture, run local STT, clear raw PCM, and stop at REVIEW.

        Never auto-dispatches the transcript to JARVIS Core.
        """
        with self._lock:
            if self._state != "listening" or self._capture_thread is None:
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "NO_ACTIVE_CAPTURE",
                    "error_message": "No push-to-talk capture session is currently listening.",
                }
            turn_id = self._turn_id
            language = self._active_language or self.config.stt.language
            thread = self._capture_thread
            turn_stop_event = self._capture_stop_event
            turn_cancel_event = self._cancel_event
            turn_stop_event.set()
            self._set_state("transcribing")

        thread.join(timeout=max(0.5, float(timeout_sec)))
        if thread.is_alive():
            try:
                self.capture.cancel()
            except Exception as exc:
                logger.debug("capture.cancel error on join timeout: %s", exc)
            thread.join(timeout=1.5)
            with self._lock:
                if self._turn_id == turn_id and not turn_cancel_event.is_set():
                    self._capture_thread = None
                    self._capture_result = None
                    self._set_state(
                        "error",
                        error_code="CAPTURE_STOP_TIMEOUT",
                        error_message="Timed out waiting for audio capture thread to stop.",
                    )
                return {
                    "ok": False,
                    "turn_id": turn_id,
                    "state": "error",
                    "error_code": "CAPTURE_STOP_TIMEOUT",
                    "error_message": "Timed out waiting for audio capture thread to stop.",
                }

        with self._lock:
            superseded = self._turn_id != turn_id
            cancelled = turn_cancel_event.is_set() or self._emergency_stopped or superseded
            if not superseded:
                capture_result = self._capture_result
                self._capture_result = None
                self._capture_thread = None
            else:
                capture_result = None

        if cancelled:
            with self._lock:
                if self._turn_id == turn_id:
                    self._pending_transcript = None
                    self._set_state("cancelled", error_code="CANCELLED", error_message="Voice turn cancelled.")
            return {
                "ok": False,
                "cancelled": True,
                "turn_id": turn_id,
                "state": "cancelled",
                "error_code": "CANCELLED",
                "error_message": "Voice turn cancelled.",
            }

        if capture_result is None:
            with self._lock:
                if self._turn_id == turn_id:
                    self._set_state(
                        "error",
                        error_code="CAPTURE_NO_RESULT",
                        error_message="Audio capture ended without returning a result.",
                    )
            return {
                "ok": False,
                "turn_id": turn_id,
                "state": "error",
                "error_code": "CAPTURE_NO_RESULT",
                "error_message": "Audio capture ended without returning a result.",
            }

        capture_summary = capture_result.to_summary_dict()
        if capture_result.stopped_reason == "cancelled":
            with self._lock:
                if self._turn_id == turn_id:
                    self._pending_transcript = None
                    self._set_state("cancelled", error_code="CANCELLED", error_message="Capture cancelled.")
            return {
                "ok": False,
                "cancelled": True,
                "turn_id": turn_id,
                "state": "cancelled",
                "capture": capture_summary,
                "error_code": "CANCELLED",
                "error_message": "Capture cancelled.",
            }

        if not capture_result.success:
            err_code = capture_result.error_code or "CAPTURE_FAILED"
            err_msg = capture_result.error_message or "Audio capture failed."
            with self._lock:
                if self._turn_id == turn_id:
                    self._set_state("error", error_code=err_code, error_message=err_msg)
            return {
                "ok": False,
                "turn_id": turn_id,
                "state": "error",
                "capture": capture_summary,
                "error_code": err_code,
                "error_message": err_msg,
            }

        if not capture_result.pcm_bytes or not capture_result.speech_detected:
            with self._lock:
                if self._turn_id == turn_id:
                    self._set_state("idle", error_code="NO_SPEECH", error_message="No speech detected.")
            return {
                "ok": True,
                "turn_id": turn_id,
                "state": "idle",
                "capture": capture_summary,
                "transcript": None,
                "review_required": False,
                "error_code": "NO_SPEECH",
                "error_message": "No speech detected.",
            }

        pcm_bytes = capture_result.pcm_bytes
        audio_format = capture_result.audio_format
        try:
            transcript = self.stt.transcribe(
                pcm_bytes,
                audio_format=audio_format,
                language=language,
                cancel_event=turn_cancel_event,
            )
        except Exception as exc:
            with self._lock:
                if self._turn_id == turn_id and not turn_cancel_event.is_set():
                    self._set_state("error", error_code="STT_EXCEPTION", error_message=str(exc))
            return {
                "ok": False,
                "turn_id": turn_id,
                "state": "error",
                "capture": capture_summary,
                "error_code": "STT_EXCEPTION",
                "error_message": str(exc),
            }
        finally:
            # Release transient raw PCM immediately after transcription (NFR-02).
            pcm_bytes = b""
            del pcm_bytes

        with self._lock:
            superseded = self._turn_id != turn_id
            cancelled = turn_cancel_event.is_set() or self._emergency_stopped or superseded

        if cancelled or transcript.error_code == "CANCELLED":
            with self._lock:
                if self._turn_id == turn_id:
                    self._pending_transcript = None
                    self._set_state("cancelled", error_code="CANCELLED", error_message="Transcription cancelled.")
            return {
                "ok": False,
                "cancelled": True,
                "turn_id": turn_id,
                "state": "cancelled",
                "capture": capture_summary,
                "error_code": "CANCELLED",
                "error_message": "Transcription cancelled.",
            }

        if not transcript.success:
            err_code = transcript.error_code or "STT_FAILED"
            err_msg = transcript.error_message or "Local speech recognition failed."
            with self._lock:
                if self._turn_id == turn_id:
                    self._set_state("error", error_code=err_code, error_message=err_msg)
            return {
                "ok": False,
                "turn_id": turn_id,
                "state": "error",
                "capture": capture_summary,
                "transcript": transcript.to_dict(),
                "error_code": err_code,
                "error_message": err_msg,
            }

        if not transcript.text.strip():
            with self._lock:
                if self._turn_id == turn_id:
                    self._set_state("idle", error_code="EMPTY_TRANSCRIPT", error_message="Transcript was empty.")
            return {
                "ok": True,
                "turn_id": turn_id,
                "state": "idle",
                "capture": capture_summary,
                "transcript": transcript.to_dict(),
                "review_required": False,
                "error_code": "EMPTY_TRANSCRIPT",
                "error_message": "Transcript was empty.",
            }

        # Always halt in REVIEW so the user explicitly confirms or edits before dispatch.
        with self._lock:
            if self._turn_id != turn_id or turn_cancel_event.is_set() or self._emergency_stopped:
                return {
                    "ok": False,
                    "cancelled": True,
                    "turn_id": turn_id,
                    "state": "cancelled",
                    "capture": capture_summary,
                    "error_code": "CANCELLED",
                    "error_message": "Transcription cancelled.",
                }
            self._pending_transcript = transcript
            self._set_state("review")

        return {
            "ok": True,
            "turn_id": turn_id,
            "state": "review",
            "capture": capture_summary,
            "transcript": transcript.to_dict(),
            "review_required": True,
            "review_reason": transcript.review_reason
            or "Confirm or edit the transcript before sending to JARVIS Core.",
        }

    def consume_review(
        self,
        edited_text: Optional[str] = None,
        *,
        accepted: bool = True,
    ) -> Dict[str, Any]:
        """Accept or reject the pending transcript after user review.

        When accepted=True, transitions REVIEW -> PROCESSING and returns the
        validated text for the bridge to pass to ``handle_chat(text, source="voice")``.
        Caller must subsequently call ``speak(...)`` or ``finish_processing()``.
        """
        with self._lock:
            if self._emergency_stopped:
                self._pending_transcript = None
                self._set_state("cancelled", error_code="EMERGENCY_STOPPED", error_message="Emergency stop is active.")
                return {
                    "ok": False,
                    "state": "cancelled",
                    "error_code": "EMERGENCY_STOPPED",
                    "error_message": "Emergency stop is active.",
                }
            if self._state != "review" or self._pending_transcript is None:
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "NO_PENDING_REVIEW",
                    "error_message": "No transcript is awaiting review.",
                }

            transcript = self._pending_transcript
            self._pending_transcript = None
            turn_id = self._turn_id

            if not accepted:
                self._set_state("idle")
                return {
                    "ok": True,
                    "accepted": False,
                    "turn_id": turn_id,
                    "state": "idle",
                }

            final_text = (edited_text if edited_text is not None else transcript.text).strip()
            if not final_text:
                self._set_state("idle", error_code="EMPTY_TRANSCRIPT", error_message="Transcript cannot be empty.")
                return {
                    "ok": False,
                    "accepted": False,
                    "turn_id": turn_id,
                    "state": "idle",
                    "error_code": "EMPTY_TRANSCRIPT",
                    "error_message": "Transcript cannot be empty.",
                }

            self._set_state("processing")
            return {
                "ok": True,
                "accepted": True,
                "turn_id": turn_id,
                "state": "processing",
                "text": final_text,
                "source": "voice",
                "language": transcript.language,
                "confidence": transcript.confidence,
                "edited": final_text != transcript.text.strip(),
            }

    def finish_processing(self) -> Dict[str, Any]:
        """Return from PROCESSING to IDLE when no TTS playback will follow."""
        with self._lock:
            if self._state == "processing":
                self._set_state("idle")
            return self.get_status()

    def speak(
        self,
        text: str,
        *,
        voice_id: Optional[str] = None,
        rate_wpm: Optional[int] = None,
        volume: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Speak assistant reply text locally via the configured TTS provider."""
        clean_text = (text or "").strip()
        with self._lock:
            if self._emergency_stopped:
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "EMERGENCY_STOPPED",
                    "error_message": "Cannot speak while emergency stop is active.",
                }
            if not clean_text:
                if self._state == "processing":
                    self._set_state("idle")
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "EMPTY_TEXT",
                    "error_message": "Cannot speak empty text.",
                }
            if self.config.tts.muted:
                if self._state == "processing":
                    self._set_state("idle")
                return {
                    "ok": True,
                    "skipped": True,
                    "reason": "muted",
                    "state": self._state,
                    "chars_spoken": 0,
                }
            if not self._tts_available():
                err = "Local TTS runtime is unavailable (no paid/cloud fallback permitted)."
                self._set_state("error", error_code="TTS_UNAVAILABLE", error_message=err)
                return {
                    "ok": False,
                    "state": "error",
                    "error_code": "TTS_UNAVAILABLE",
                    "error_message": err,
                }
            if self._state == "listening":
                return {
                    "ok": False,
                    "state": self._state,
                    "error_code": "SESSION_BUSY",
                    "error_message": "Cannot start TTS while microphone capture is active.",
                }

            tts_cancel_event = threading.Event()
            tts_call_id = new_id("ttscall")
            self._tts_cancel_event = tts_cancel_event
            self._tts_call_id = tts_call_id
            self._set_state("speaking")

        req = TTSRequest(
            text=clean_text,
            voice_id=voice_id or self.config.tts.voice_id,
            language=self.config.tts.language,
            rate_wpm=int(rate_wpm or self.config.tts.rate_wpm),
            volume=float(self.config.tts.volume if volume is None else volume),
            output_device_id=self.config.audio.output_device_id,
            interruptible=self.config.tts.interruptible,
        )
        try:
            tts_result = self.tts.synthesize_and_speak(req, cancel_event=tts_cancel_event)
        except Exception as exc:
            with self._lock:
                if self._tts_call_id == tts_call_id and not tts_cancel_event.is_set():
                    self._last_tts_end_monotonic = time.monotonic()
                    self._set_state("error", error_code="TTS_EXCEPTION", error_message=str(exc))
            return {
                "ok": False,
                "state": "error",
                "error_code": "TTS_EXCEPTION",
                "error_message": str(exc),
            }

        with self._lock:
            is_current = self._tts_call_id == tts_call_id
            if is_current:
                self._last_tts_end_monotonic = time.monotonic()
            if tts_result.cancelled or tts_cancel_event.is_set() or self._emergency_stopped or not is_current:
                if is_current:
                    self._set_state("cancelled", error_code="CANCELLED", error_message="Speech interrupted.")
                return {
                    "ok": False,
                    "cancelled": True,
                    "state": "cancelled",
                    "tts_result": tts_result.to_dict(),
                    "error_code": "CANCELLED",
                    "error_message": "Speech interrupted.",
                }
            if not tts_result.success:
                self._set_state(
                    "error",
                    error_code=tts_result.error_code or "TTS_FAILED",
                    error_message=tts_result.error_message or "Local TTS failed.",
                )
                return {
                    "ok": False,
                    "state": "error",
                    "tts_result": tts_result.to_dict(),
                    "error_code": tts_result.error_code or "TTS_FAILED",
                    "error_message": tts_result.error_message or "Local TTS failed.",
                }
            self._set_state("idle")
            return {
                "ok": True,
                "state": "idle",
                "tts_result": tts_result.to_dict(),
                "chars_spoken": tts_result.chars_spoken,
            }

    def stop_speaking(self, reason: str = "tts_interrupted") -> Dict[str, Any]:
        """Interrupt active local TTS playback without discarding a pending review."""
        self._tts_cancel_event.set()
        try:
            self.tts.stop()
        except Exception as exc:
            logger.debug("tts.stop error: %s", exc)
        with self._lock:
            if self._state == "speaking":
                self._last_tts_end_monotonic = time.monotonic()
                self._set_state("cancelled", error_code="CANCELLED", error_message=reason)
            return self.get_status()

    def cancel(self, reason: str = "user_cancelled", *, clear_review: bool = True) -> Dict[str, Any]:
        """Immediately cancel any active capture, STT, processing, or TTS."""
        self._cancel_event.set()
        self._capture_stop_event.set()
        self._tts_cancel_event.set()
        try:
            self.capture.cancel()
        except Exception as exc:
            logger.debug("capture.cancel error: %s", exc)
        try:
            cancel_active = getattr(self.stt, "cancel_active", None)
            if callable(cancel_active):
                cancel_active()
        except Exception as exc:
            logger.debug("stt.cancel_active error: %s", exc)
        try:
            self.tts.stop()
        except Exception as exc:
            logger.debug("tts.stop error: %s", exc)

        with self._lock:
            if clear_review:
                self._pending_transcript = None
            if self._state != "idle":
                if self._state == "speaking":
                    self._last_tts_end_monotonic = time.monotonic()
                self._set_state("cancelled", error_code="CANCELLED", error_message=reason)
            return self.get_status()
