"""Deterministic fake TTS provider exclusively for automated offline tests."""

from __future__ import annotations

import threading
import time
from typing import Any, List, Optional

from ..contracts import TTSBackendType, TTSRequest, TTSResult, TTSVoiceInfo


class FakeTTSProvider:
    """In-memory fake TTS provider recording spoken requests cleanly."""

    def __init__(
        self,
        *,
        available: bool = True,
        should_fail: bool = False,
        delay_sec: float = 0.0,
        voices: Optional[List[TTSVoiceInfo]] = None,
    ) -> None:
        self._available = available
        self.should_fail = should_fail
        self.delay_sec = delay_sec
        self._voices = voices or [
            TTSVoiceInfo(
                voice_id="fake-en-us",
                name="Fake English US",
                locale="en_US",
                backend=TTSBackendType.FAKE,
                license="test-fixture",
                is_default=True,
            ),
            TTSVoiceInfo(
                voice_id="fake-ta-in",
                name="Fake Tamil IN",
                locale="ta_IN",
                backend=TTSBackendType.FAKE,
                license="test-fixture",
            ),
        ]
        self.spoken_requests: List[TTSRequest] = []
        self.stop_count = 0
        self._stop_event = threading.Event()

    @property
    def backend_name(self) -> str:
        return "fake"

    def is_available(self) -> bool:
        return self._available

    def list_voices(self) -> List[TTSVoiceInfo]:
        return list(self._voices) if self._available else []

    def synthesize_and_speak(
        self,
        request: TTSRequest,
        *,
        cancel_event: Any = None,
    ) -> TTSResult:
        self._stop_event.clear()
        if not self._available:
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                error_code="TTS_UNAVAILABLE",
                error_message="Simulated unavailable TTS backend.",
            )
        if not request.text.strip():
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                error_code="EMPTY_TEXT",
                error_message="Empty text.",
            )
        start = time.monotonic()
        if self.delay_sec > 0:
            deadline = time.monotonic() + self.delay_sec
            while time.monotonic() < deadline:
                if self._stop_event.is_set() or (cancel_event is not None and cancel_event.is_set()):
                    return TTSResult(
                        success=False,
                        request_id=request.request_id,
                        backend=self.backend_name,
                        voice_id=request.voice_id,
                        cancelled=True,
                        latency_ms=round((time.monotonic() - start) * 1000.0, 2),
                        error_code="CANCELLED",
                        error_message="Simulated speech interruption.",
                    )
                time.sleep(0.01)
        elif self._stop_event.is_set() or (cancel_event is not None and cancel_event.is_set()):
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                voice_id=request.voice_id,
                cancelled=True,
                error_code="CANCELLED",
                error_message="Cancelled before speaking.",
            )
        if self.should_fail:
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                voice_id=request.voice_id,
                error_code="TTS_FAILED",
                error_message="Simulated TTS synthesis failure.",
            )
        self.spoken_requests.append(request)
        return TTSResult(
            success=True,
            request_id=request.request_id,
            backend=self.backend_name,
            voice_id=request.voice_id or "fake-en-us",
            latency_ms=round((time.monotonic() - start) * 1000.0, 2),
            first_audio_ms=10.0,
            chars_spoken=len(request.text),
        )

    def stop(self) -> None:
        self.stop_count += 1
        self._stop_event.set()
