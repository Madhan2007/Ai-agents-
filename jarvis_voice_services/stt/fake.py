"""Deterministic fake STT provider exclusively for automated offline tests."""

from __future__ import annotations

import time
from typing import Any, List, Optional, Tuple

from ..contracts import AudioFormat, TranscriptResult, TranscriptSegment


class FakeSTTProvider:
    """In-memory deterministic STT fake (never proves real hardware accuracy)."""

    def __init__(
        self,
        *,
        model_id: str = "fake-base",
        fixed_text: str = "what time is it",
        language: str = "en",
        confidence: Optional[float] = 0.92,
        fail_load: bool = False,
        fail_transcribe: bool = False,
        error_code: Optional[str] = None,
        delay_sec: float = 0.0,
        review_threshold: float = 0.65,
    ) -> None:
        self._model_id = model_id
        self.fixed_text = fixed_text
        self.language = language
        self.confidence = confidence
        self.fail_load = fail_load
        self.fail_transcribe = fail_transcribe
        self.error_code = error_code
        self.delay_sec = delay_sec
        self.review_threshold = review_threshold
        self._loaded = False
        self.call_count = 0
        self.load_count = 0
        self.unload_count = 0
        self.last_audio_len = 0
        self.history: List[str] = []

    @property
    def backend_name(self) -> str:
        return "fake"

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def is_available(self) -> bool:
        return True

    def load(self) -> Tuple[bool, Optional[str]]:
        self.load_count += 1
        if self.fail_load:
            self._loaded = False
            return False, "Simulated model load failure"
        self._loaded = True
        return True, None

    def unload(self) -> None:
        self.unload_count += 1
        self._loaded = False

    def transcribe(
        self,
        pcm_bytes: bytes,
        *,
        audio_format: AudioFormat,
        language: Optional[str] = None,
        cancel_event: Any = None,
    ) -> TranscriptResult:
        self.call_count += 1
        self.last_audio_len = len(pcm_bytes)
        audio_duration_ms = (
            (len(pcm_bytes) / audio_format.bytes_per_second) * 1000.0
            if audio_format.bytes_per_second
            else 0.0
        )
        if not pcm_bytes:
            return TranscriptResult(
                success=False,
                backend=self.backend_name,
                model_id=self.model_id,
                error_code="EMPTY_AUDIO",
                error_message="Empty PCM buffer.",
            )
        if not self._loaded:
            ok, err = self.load()
            if not ok:
                return TranscriptResult(
                    success=False,
                    backend=self.backend_name,
                    model_id=self.model_id,
                    audio_duration_ms=audio_duration_ms,
                    error_code="MODEL_LOAD_FAILED",
                    error_message=err,
                )
        start = time.monotonic()
        if self.delay_sec > 0:
            if cancel_event is not None and cancel_event.wait(self.delay_sec):
                return TranscriptResult(
                    success=False,
                    backend=self.backend_name,
                    model_id=self.model_id,
                    latency_ms=(time.monotonic() - start) * 1000.0,
                    audio_duration_ms=audio_duration_ms,
                    error_code="CANCELLED",
                    error_message="Cancelled during fake transcription.",
                )
        if cancel_event is not None and cancel_event.is_set():
            return TranscriptResult(
                success=False,
                backend=self.backend_name,
                model_id=self.model_id,
                audio_duration_ms=audio_duration_ms,
                error_code="CANCELLED",
                error_message="Cancelled before fake transcription.",
            )
        if self.fail_transcribe:
            return TranscriptResult(
                success=False,
                backend=self.backend_name,
                model_id=self.model_id,
                latency_ms=(time.monotonic() - start) * 1000.0,
                audio_duration_ms=audio_duration_ms,
                error_code=self.error_code or "TRANSCRIPTION_FAILED",
                error_message="Simulated STT failure.",
            )

        self.history.append(self.fixed_text)
        needs_review = self.confidence is not None and self.confidence < self.review_threshold
        seg = TranscriptSegment(
            start_ms=0,
            end_ms=int(audio_duration_ms),
            text=self.fixed_text,
            confidence=self.confidence,
        )
        return TranscriptResult(
            success=True,
            text=self.fixed_text,
            language=language or self.language,
            confidence=self.confidence,
            segments=(seg,),
            backend=self.backend_name,
            model_id=self.model_id,
            latency_ms=round((time.monotonic() - start) * 1000.0, 2),
            audio_duration_ms=round(audio_duration_ms, 2),
            rtf=0.05 if audio_duration_ms > 0 else None,
            needs_review=needs_review,
            review_reason="Low confidence" if needs_review else None,
        )
