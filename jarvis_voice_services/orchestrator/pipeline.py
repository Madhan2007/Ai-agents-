"""End-to-end voice pipeline orchestrator.

Workflow:
    Microphone -> Audio Capture -> STT -> (Transcript Review)
    -> JARVIS Core -> Response -> TTS -> Speaker

Safeguards:
- Prevents overlapping audio sessions via non-blocking session lock.
- Prevents TTS-to-mic feedback loops by suspending mic during playback and
  enforcing a configurable post-playback cooldown window.
- Supports immediate cancellation from any active state.
- Clears transient raw PCM audio in memory immediately after transcription.
- Never persists raw audio by default (NFR-02).
- Typed fallback works even when audio/STT/TTS are unavailable.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Callable, Optional

from ..config import VoiceDesktopConfig
from ..contracts import (
    AudioCaptureProtocol,
    AudioCaptureResult,
    CoreBackendProtocol,
    CoreRequest,
    CoreResponse,
    STTProviderProtocol,
    TranscriptResult,
    TTSProviderProtocol,
    TTSRequest,
    TTSResult,
    VoiceSessionState,
    VoiceTurnResult,
)
from .state_machine import VoiceEventCallback, VoiceStateMachine

logger = logging.getLogger(__name__)

# Optional callback receiving a TranscriptResult and returning (accepted, edited_text).
TranscriptReviewer = Callable[[TranscriptResult], tuple[bool, str]]


class VoicePipelineOrchestrator:
    """Coordinates audio capture, local STT, Core dispatch, and interruptible TTS."""

    def __init__(
        self,
        *,
        config: Optional[VoiceDesktopConfig] = None,
        capture: AudioCaptureProtocol,
        stt: STTProviderProtocol,
        tts: TTSProviderProtocol,
        backend: CoreBackendProtocol,
        transcript_reviewer: Optional[TranscriptReviewer] = None,
    ) -> None:
        self.config = config or VoiceDesktopConfig()
        self.capture = capture
        self.stt = stt
        self.tts = tts
        self.backend = backend
        self.transcript_reviewer = transcript_reviewer

        self.state_machine = VoiceStateMachine(session_id=self.config.orchestrator.session_id)
        self._session_lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._last_tts_end_monotonic: float = 0.0
        self._is_speaking = False

    @property
    def state(self) -> VoiceSessionState:
        return self.state_machine.state

    def add_listener(self, callback: VoiceEventCallback) -> None:
        self.state_machine.add_listener(callback)

    def remove_listener(self, callback: VoiceEventCallback) -> None:
        self.state_machine.remove_listener(callback)

    def cancel(self, reason: str = "user_cancelled") -> bool:
        """Cancel any active capture, transcription, processing, or speech."""
        self._cancel_event.set()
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

        if self.state_machine.state not in (VoiceSessionState.IDLE, VoiceSessionState.CANCELLED):
            if self.state_machine.can_transition(VoiceSessionState.CANCELLED):
                self.state_machine.transition(VoiceSessionState.CANCELLED, reason=reason)
        return True

    def _in_feedback_cooldown(self) -> bool:
        cooldown_sec = self.config.orchestrator.feedback_cooldown_ms / 1000.0
        if cooldown_sec <= 0 or self._last_tts_end_monotonic <= 0:
            return False
        return (time.monotonic() - self._last_tts_end_monotonic) < cooldown_sec

    async def run_voice_turn(
        self,
        *,
        stop_event: Optional[threading.Event] = None,
        speak_response: bool = True,
        language: Optional[str] = None,
    ) -> VoiceTurnResult:
        """Execute one complete push-to-talk voice turn."""
        started = time.monotonic()
        session_id = self.state_machine.session_id

        # Prevent overlapping audio sessions.
        if not self._session_lock.acquire(blocking=False):
            return VoiceTurnResult(
                session_id=session_id,
                final_state=self.state_machine.state,
                success=False,
                error_code="SESSION_BUSY",
                error_message="Another voice session is already active.",
                total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
            )

        pcm_bytes: bytes = b""
        capture_summary: Optional[dict] = None
        transcript: Optional[TranscriptResult] = None
        core_response: Optional[CoreResponse] = None
        tts_result: Optional[TTSResult] = None
        try:
            # Prevent feedback loop if TTS is speaking or within cooldown.
            if self._is_speaking and self.config.orchestrator.suspend_mic_during_tts:
                return VoiceTurnResult(
                    session_id=session_id,
                    final_state=self.state_machine.state,
                    success=False,
                    error_code="MIC_SUSPENDED_DURING_TTS",
                    error_message="Microphone suspended while TTS is speaking to prevent feedback loops.",
                    total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
                )
            if self._in_feedback_cooldown():
                remaining = (self.config.orchestrator.feedback_cooldown_ms / 1000.0) - (
                    time.monotonic() - self._last_tts_end_monotonic
                )
                if remaining > 0:
                    time.sleep(min(remaining, 0.5))

            self._cancel_event.clear()
            if self.state_machine.state != VoiceSessionState.IDLE:
                self.state_machine.reset(reason="new_turn")

            # 1. LISTENING (local microphone capture on worker thread so event loop stays responsive)
            self.state_machine.transition(VoiceSessionState.LISTENING, reason="push_to_talk_start")
            capture_result: AudioCaptureResult = await asyncio.to_thread(
                self.capture.capture,
                device_id=self.config.audio.input_device_id,
                max_duration_sec=self.config.audio.recording_timeout_sec,
                stop_event=stop_event or self._cancel_event,
            )
            capture_summary = capture_result.to_summary_dict()

            if self._cancel_event.is_set() or capture_result.stopped_reason == "cancelled":
                return self._finish_cancelled(session_id, started, capture_summary)

            if not capture_result.success:
                return self._finish_error(
                    session_id,
                    started,
                    error_code=capture_result.error_code or "CAPTURE_FAILED",
                    error_message=capture_result.error_message or "Audio capture failed.",
                    capture_summary=capture_summary,
                )

            if not capture_result.pcm_bytes or not capture_result.speech_detected:
                self.state_machine.transition(VoiceSessionState.IDLE, reason="no_speech_detected")
                return VoiceTurnResult(
                    session_id=session_id,
                    final_state=VoiceSessionState.IDLE,
                    success=True,
                    capture=capture_summary,
                    total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
                    error_code="NO_SPEECH",
                    error_message="No speech detected.",
                )

            pcm_bytes = capture_result.pcm_bytes
            audio_format = capture_result.audio_format

            # 2. TRANSCRIBING (local STT on worker thread)
            self.state_machine.transition(VoiceSessionState.TRANSCRIBING, reason="capture_complete")
            transcript = await asyncio.to_thread(
                self.stt.transcribe,
                pcm_bytes,
                audio_format=audio_format,
                language=language or self.config.stt.language,
                cancel_event=self._cancel_event,
            )
            # Release transient raw PCM immediately after transcription (NFR-02).
            pcm_bytes = b""

            if self._cancel_event.is_set() or transcript.error_code == "CANCELLED":
                return self._finish_cancelled(session_id, started, capture_summary, transcript=transcript)

            if not transcript.success:
                return self._finish_error(
                    session_id,
                    started,
                    error_code=transcript.error_code or "STT_FAILED",
                    error_message=transcript.error_message or "Speech recognition failed.",
                    capture_summary=capture_summary,
                    transcript=transcript,
                )

            clean_text = transcript.text.strip()
            if not clean_text:
                self.state_machine.transition(VoiceSessionState.IDLE, reason="empty_transcript")
                return VoiceTurnResult(
                    session_id=session_id,
                    final_state=VoiceSessionState.IDLE,
                    success=True,
                    capture=capture_summary,
                    transcript=transcript,
                    total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
                    error_code="EMPTY_TRANSCRIPT",
                    error_message="Transcript was empty.",
                )

            # Transcript review gate: never silently dispatch low-confidence or
            # experimental (Tamil/Tanglish/auto) transcripts without confirmation.
            should_review = self.config.orchestrator.require_transcript_review or (
                self.config.orchestrator.review_on_low_confidence and transcript.needs_review
            )
            if should_review:
                if self.transcript_reviewer is None:
                    self.state_machine.transition(
                        VoiceSessionState.IDLE,
                        reason="review_required_no_reviewer",
                    )
                    return VoiceTurnResult(
                        session_id=session_id,
                        final_state=VoiceSessionState.IDLE,
                        success=False,
                        capture=capture_summary,
                        transcript=transcript,
                        review_accepted=False,
                        total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
                        error_code="REVIEW_REQUIRED",
                        error_message=(
                            transcript.review_reason
                            or "Transcript confirmation is required before dispatch, but no reviewer is attached."
                        ),
                    )
                accepted, reviewed_text = self.transcript_reviewer(transcript)
                if not accepted:
                    self.state_machine.transition(VoiceSessionState.IDLE, reason="review_rejected")
                    return VoiceTurnResult(
                        session_id=session_id,
                        final_state=VoiceSessionState.IDLE,
                        success=True,
                        capture=capture_summary,
                        transcript=transcript,
                        review_accepted=False,
                        total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
                    )
                clean_text = reviewed_text.strip() or clean_text

            # 3. PROCESSING (dispatch to JARVIS Core)
            self.state_machine.transition(
                VoiceSessionState.PROCESSING,
                reason="dispatch_to_core",
                transcript=clean_text,
            )
            core_req = CoreRequest(
                text=clean_text,
                source="voice",
                session_id=session_id,
                language=transcript.language,
                transcript_confidence=transcript.confidence,
            )
            core_response = await self.backend.process_request(core_req)

            if self._cancel_event.is_set():
                return self._finish_cancelled(
                    session_id, started, capture_summary, transcript=transcript, core_response=core_response
                )

            # 4. SPEAKING (local interruptible TTS)
            wants_speech = (
                speak_response
                and core_response.speak_response
                and not self.config.tts.muted
                and bool(core_response.response_text.strip())
                and self.tts.is_available()
            )
            if wants_speech:
                self.state_machine.transition(VoiceSessionState.SPEAKING, reason="tts_playback")
                self._is_speaking = True
                try:
                    tts_req = TTSRequest(
                        text=core_response.response_text,
                        voice_id=self.config.tts.voice_id,
                        language=self.config.tts.language,
                        rate_wpm=self.config.tts.rate_wpm,
                        volume=self.config.tts.volume,
                        output_device_id=self.config.audio.output_device_id,
                        interruptible=self.config.tts.interruptible,
                    )
                    tts_result = await asyncio.to_thread(
                        self.tts.synthesize_and_speak,
                        tts_req,
                        cancel_event=self._cancel_event,
                    )
                finally:
                    self._is_speaking = False
                    self._last_tts_end_monotonic = time.monotonic()

                if self._cancel_event.is_set() or tts_result.cancelled:
                    return self._finish_cancelled(
                        session_id,
                        started,
                        capture_summary,
                        transcript=transcript,
                        core_response=core_response,
                        tts_result=tts_result,
                    )
                if not tts_result.success:
                    return self._finish_error(
                        session_id,
                        started,
                        error_code=tts_result.error_code or "TTS_FAILED",
                        error_message=tts_result.error_message or "Speech synthesis failed.",
                        capture_summary=capture_summary,
                        transcript=transcript,
                        core_response=core_response,
                        tts_result=tts_result,
                    )

            self.state_machine.transition(VoiceSessionState.IDLE, reason="turn_complete")
            return VoiceTurnResult(
                session_id=session_id,
                final_state=VoiceSessionState.IDLE,
                success=core_response.success,
                capture=capture_summary,
                transcript=transcript,
                core_response=core_response,
                tts_result=tts_result,
                total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
                error_code=None if core_response.success else core_response.status,
                error_message=core_response.error_message,
            )
        except Exception as exc:
            logger.exception("Unexpected error during voice turn")
            return self._finish_error(
                session_id,
                started,
                error_code="PIPELINE_EXCEPTION",
                error_message=str(exc),
                capture_summary=capture_summary,
                transcript=transcript,
                core_response=core_response,
                tts_result=tts_result,
            )
        finally:
            pcm_bytes = b""
            del pcm_bytes
            self._is_speaking = False
            self._session_lock.release()

    async def run_text_turn(self, text: str, *, speak_response: bool = False) -> VoiceTurnResult:
        """Typed fallback path (works even when mic/STT/TTS are unavailable)."""
        started = time.monotonic()
        session_id = self.state_machine.session_id
        if not self._session_lock.acquire(blocking=False):
            return VoiceTurnResult(
                session_id=session_id,
                final_state=self.state_machine.state,
                success=False,
                error_code="SESSION_BUSY",
                error_message="Another session is active.",
            )
        try:
            self._cancel_event.clear()
            if self.state_machine.state != VoiceSessionState.IDLE:
                self.state_machine.reset(reason="typed_turn")
            self.state_machine.transition(VoiceSessionState.PROCESSING, reason="typed_input", transcript=text)
            core_response = await self.backend.process_request(
                CoreRequest(text=text, source="typed", session_id=session_id)
            )
            tts_result: Optional[TTSResult] = None
            if speak_response and not self.config.tts.muted and core_response.response_text.strip() and self.tts.is_available():
                self.state_machine.transition(VoiceSessionState.SPEAKING, reason="tts_playback")
                self._is_speaking = True
                try:
                    tts_result = await asyncio.to_thread(
                        self.tts.synthesize_and_speak,
                        TTSRequest(
                            text=core_response.response_text,
                            voice_id=self.config.tts.voice_id,
                            rate_wpm=self.config.tts.rate_wpm,
                            volume=self.config.tts.volume,
                        ),
                        cancel_event=self._cancel_event,
                    )
                finally:
                    self._is_speaking = False
                    self._last_tts_end_monotonic = time.monotonic()
            self.state_machine.transition(VoiceSessionState.IDLE, reason="typed_turn_complete")
            return VoiceTurnResult(
                session_id=session_id,
                final_state=VoiceSessionState.IDLE,
                success=core_response.success,
                core_response=core_response,
                tts_result=tts_result,
                total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
            )
        except Exception as exc:
            return self._finish_error(
                session_id, started, error_code="TYPED_TURN_ERROR", error_message=str(exc)
            )
        finally:
            self._is_speaking = False
            self._session_lock.release()

    def _finish_cancelled(
        self,
        session_id: str,
        started: float,
        capture_summary: Optional[dict],
        *,
        transcript: Optional[TranscriptResult] = None,
        core_response: Optional[CoreResponse] = None,
        tts_result: Optional[TTSResult] = None,
    ) -> VoiceTurnResult:
        if self.state_machine.state != VoiceSessionState.CANCELLED:
            if self.state_machine.can_transition(VoiceSessionState.CANCELLED):
                self.state_machine.transition(VoiceSessionState.CANCELLED, reason="turn_cancelled")
        return VoiceTurnResult(
            session_id=session_id,
            final_state=VoiceSessionState.CANCELLED,
            success=False,
            capture=capture_summary,
            transcript=transcript,
            core_response=core_response,
            tts_result=tts_result,
            cancelled=True,
            total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
            error_code="CANCELLED",
            error_message="Voice session cancelled.",
        )

    def _finish_error(
        self,
        session_id: str,
        started: float,
        *,
        error_code: str,
        error_message: str,
        capture_summary: Optional[dict] = None,
        transcript: Optional[TranscriptResult] = None,
        core_response: Optional[CoreResponse] = None,
        tts_result: Optional[TTSResult] = None,
    ) -> VoiceTurnResult:
        if self.state_machine.can_transition(VoiceSessionState.ERROR):
            self.state_machine.transition(
                VoiceSessionState.ERROR,
                reason=error_message,
                error_code=error_code,
            )
        return VoiceTurnResult(
            session_id=session_id,
            final_state=VoiceSessionState.ERROR,
            success=False,
            capture=capture_summary,
            transcript=transcript,
            core_response=core_response,
            tts_result=tts_result,
            total_latency_ms=round((time.monotonic() - started) * 1000.0, 2),
            error_code=error_code,
            error_message=error_message,
        )
