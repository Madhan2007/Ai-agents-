"""Voice engine interface for JARVIS G5.

Defines the contract for STT, TTS, and push-to-talk operations.
All voice operations use deterministic fake providers for P0 offline testing.
Never call every provider for one request. Use deterministic local logic first.
"""

from __future__ import annotations
from enum import Enum

import json
import subprocess
import tempfile
import time
import logging
from typing import Optional, Dict, Any, List, Tuple
from dataclasses import dataclass, field

from .engine_interface import (
    AgentEngine,
    AgentRequest,
    AgentResponse,
    EngineStatus,
    EngineResult,
    EngineConfig,
    session_manager,
)

logger = logging.getLogger(__name__)


# --- Voice Intent Models ---

class VoiceIntent(Enum):
    """Recognized voice intents."""
    NONE = "none"
    TIME = "time"
    STATUS = "status"
    OPEN_APP = "open_app"
    CREATE_NOTE = "create_note"
    DELETE = "delete"
    UNKNOWN = "unknown"


@dataclass
class VoiceConfig:
    """Configuration for voice operations."""
    enabled: bool = False  # P0: voice disabled by default
    listen_timeout_sec: float = 5.0
    phrase_time_limit_sec: float = 10.0
    auto_stop_duration_sec: float = 1.0
    wake_word: str = "jarvis"  # Wake word for push-to-talk activation
    fallback_intent: VoiceIntent = VoiceIntent.NONE


@dataclass
class VoiceResult:
    """Result of a voice listening operation."""
    success: bool
    intent: VoiceIntent
    text: str = ""  # Recognized speech text
    confidence: float = 0.0
    execution_time_ms: float = 0.0
    error: Optional[str] = None


# --- Fake STT Engine ---

class FakeSTTEngine(AgentEngine):
    """Deterministic fake Speech-To-Text engine for offline testing.

    Simulates speech recognition without external API calls.
    Used for test suites, regression testing, and offline development.
    """

    def __init__(self, config: VoiceConfig = None, fixed_text: str = ""):
        super().__init__(EngineConfig(name="fake-stt"))
        self.config = config or VoiceConfig()
        self.fixed_text = fixed_text
        self._listen_count = 0

    def initialize(self) -> None:
        self.status = EngineStatus.IDLE
        logger.info("Fake STT engine initialized")

    async def terminate(self) -> None:
        self.status = EngineStatus.IDLE
        logger.info("Fake STT engine terminated")

    async def submit(self, request: AgentRequest) -> AgentResponse:
        """Submit a listen request and return recognized text."""
        if not self.can_accept():
            return AgentResponse(
                status=EngineResult.DENIED.value,
                content="STT engine circuit breaker or cooldown active",
                execution_time_ms=0.0,
            )

        self.status = EngineStatus.BUSY
        self.request_count += 1

        # Simulate listening time
        import asyncio
        await asyncio.sleep(0.05)

        # Generate deterministic recognition result
        prompt = request.prompt.lower() if request.prompt else ""

        if "time" in prompt or "clock" in prompt:
            recognized = "what time is it"
        elif "status" in prompt or "how are" in prompt:
            recognized = "jarvis status"
        elif "open" in prompt:
            recognized = "open editor"
        elif "remember" in prompt or "note" in prompt:
            recognized = "remember my editor is vs code"
        elif "cancel" in prompt or "stop" in prompt:
            recognized = "cancel that"
        elif self.fixed_text:
            recognized = self.fixed_text
        else:
            recognized = ""

        # Build response content based on recognized intent
        intent = VoiceIntent.NONE
        if recognized and "time" in recognized:
            intent = VoiceIntent.TIME
        elif recognized and ("status" in recognized or "how are" in recognized):
            intent = VoiceIntent.STATUS
        elif recognized and "open" in recognized:
            intent = VoiceIntent.OPEN_APP
        elif recognized and ("remember" in recognized or "note" in recognized):
            intent = VoiceIntent.CREATE_NOTE
        elif recognized and ("cancel" in recognized or "stop" in recognized):
            intent = VoiceIntent.DELETE
        elif recognized:
            intent = VoiceIntent.UNKNOWN

        # Build output text
        output_map = {
            VoiceIntent.TIME: "Current time: local deterministic",
            VoiceIntent.STATUS: "JARVIS status: operational (local mode)",
            VoiceIntent.OPEN_APP: "Opening registered application (verified)",
            VoiceIntent.CREATE_NOTE: "Note recorded: locally persisted",
            VoiceIntent.DELETE: "Cancellation requested",
            VoiceIntent.UNKNOWN: "I didn't understand that",
            VoiceIntent.NONE: "",
        }

        content = output_map.get(intent, recognized if recognized else "")

        response = AgentResponse(
            id=request.id,
            content=content,
            intent=intent.value,
            route="local",
            status=EngineResult.OK.value,
            execution_time_ms=42.0,
            tokens_used=31,
            approved=request.approved,
            metadata={"engine": "fake-stt", "mode": "deterministic"},
        )

        self.status = EngineStatus.IDLE
        return response

    def cancel(self, request_id: str) -> bool:
        """Fake STT cancellation always succeeds."""
        logger.info("Fake STT cancellation: %s", request_id)
        return True

    def get_status(self) -> Dict[str, Any]:
        return {
            "name": "fake-stt",
            "status": self.status.value,
            "listening": self.status == EngineStatus.BUSY,
            "request_count": self.request_count,
        }


# --- Fake TTS Engine ---

class FakeTTSEngine(AgentEngine):
    """Deterministic fake Text-To-Speech engine for offline testing.

    Simulates speech synthesis without external API calls.
    Used for test suites and offline development.
    """

    def __init__(self, config: VoiceConfig = None):
        super().__init__(EngineConfig(name="fake-tts"))
        self.config = config or VoiceConfig()

    def initialize(self) -> None:
        self.status = EngineStatus.IDLE
        logger.info("Fake TTS engine initialized")

    async def terminate(self) -> None:
        self.status = EngineStatus.IDLE
        logger.info("Fake TTS engine terminated")

    async def submit(self, request: AgentRequest) -> AgentResponse:
        """Submit a TTS request and return synthesized audio result."""
        if not self.can_accept():
            return AgentResponse(
                status=EngineResult.DENIED.value,
                content="TTS engine circuit breaker or cooldown active",
                execution_time_ms=0.0,
            )

        self.status = EngineStatus.BUSY
        self.request_count += 1

        # Simulate TTS processing time
        import asyncio
        await asyncio.sleep(0.03)

        # Build deterministic TTS response
        text = request.prompt or ""

        # Truncate if too long
        max_chars = 200
        display_text = text[:max_chars] + ("..." if len(text) > max_chars else text)

        # Build output based on text content
        if "time" in text.lower():
            content = "Time announcement: local time determined"
        elif "status" in text.lower():
            content = "JARVIS status: all subsystems nominal"
        elif "note" in text.lower() or "remember" in text.lower():
            content = f"Note spoken: {display_text}"
        elif "cancel" in text.lower() or "stop" in text.lower():
            content = "Cancellation command spoken"
        elif text:
            content = f"TTS: {display_text}"
        else:
            content = "Text spoken locally"

        response = AgentResponse(
            id=request.id,
            content=content,
            intent="DETERMINISTIC",
            route="local",
            status=EngineResult.OK.value,
            execution_time_ms=38.0,
            tokens_used=24,
            approved=request.approved,
            metadata={"engine": "fake-tts", "mode": "deterministic"},
        )

        self.status = EngineStatus.IDLE
        return response

    def cancel(self, request_id: str) -> bool:
        """Fake TTS cancellation always succeeds."""
        logger.info("Fake TTS cancellation: %s", request_id)
        return True

    def get_status(self) -> Dict[str, Any]:
        return {
            "name": "fake-tts",
            "status": self.status.value,
            "speaking": self.status == EngineStatus.BUSY,
            "request_count": self.request_count,
        }


# --- Voice Session Manager ---

class VoiceSessionManager:
    """Manages voice sessions and push-to-talk state."""

    def __init__(self):
        self.stt_engine: Optional[FakeSTTEngine] = None
        self.tts_engine: Optional[FakeTTSEngine] = None
        self.is_listening: bool = False
        self.is_talking: bool = False
        self.wake_word_detected: bool = False
        self.last_phrase_time: float = 0.0
        self._activation_count: int = 0
        self._silence_count: int = 0

    def initialize(self, stt_engine: FakeSTTEngine, tts_engine: FakeTTSEngine) -> None:
        """Initialize both STT and TTS engines."""
        self.stt_engine = stt_engine
        self.tts_engine = tts_engine

        if self.stt_engine:
            self.stt_engine.initialize()
        if self.tts_engine:
            self.tts_engine.initialize()

        logger.info("Voice session manager initialized")

    def terminate(self) -> None:
        """Clean shutdown of voice engines."""
        if self.stt_engine:
            asyncio.create_task(self.stt_engine.terminate())
        if self.tts_engine:
            asyncio.create_task(self.tts_engine.terminate())

        self.stt_engine = None
        self.tts_engine = None
        self.is_listening = False
        self.is_talking = False
        logger.info("Voice session manager terminated")

    def start_listening(self) -> None:
        """Start push-to-talk listening session."""
        self.is_listening = True
        self.wake_word_detected = False
        self._activation_count = 0
        self._silence_count = 0
        self.last_phrase_time = time.time()
        logger.info("Voice listening started")

    def stop_listening(self) -> None:
        """Stop push-to-talk listening session."""
        self.is_listening = False
        self.is_talking = False
        logger.info("Voice listening stopped")

    def detect_wake_word(self, audio_data: bytes) -> bool:
        """Detect wake word in audio data (fake implementation)."""
        # In a real implementation, this would use audio processing
        # For fake mode, simulate wake word detection
        self._activation_count += 1
        # Simulate wake word detection every few activations
        if self._activation_count % 3 == 0:
            self.wake_word_detected = True
            return True
        self.wake_word_detected = False
        return False

    def on_silence_detected(self) -> None:
        """Called when silence is detected after speech."""
        self._silence_count += 1
        current_time = time.time()
        elapsed = current_time - self.last_phrase_time

        # If enough silence has passed, stop talking
        if elapsed >= 1.0:  # 1 second silence threshold
            self.is_talking = False
            logger.info("Silence detected, stopping TTS")
        else:
            # Reset timer for multi-phrase sessions
            self.last_phrase_time = current_time

    def get_status(self) -> Dict[str, Any]:
        """Return overall voice system status."""
        stt_status = self.stt_engine.get_status() if self.stt_engine else {"status": "not_initialized"}
        tts_status = self.tts_engine.get_status() if self.tts_engine else {"status": "not_initialized"}

        return {
            "listening": self.is_listening,
            "talking": self.is_talking,
            "wake_word_detected": self.wake_word_detected,
            "stt_engine": stt_status,
            "tts_engine": tts_status,
            "activation_count": self._activation_count,
            "silence_count": self._silence_count,
        }


# --- Convenience factory functions ---

def create_default_voice_config() -> VoiceConfig:
    """Create voice config with P0 defaults (all disabled)."""
    return VoiceConfig(enabled=False)


def create_fake_voice_systems() -> tuple:
    """Create fake voice systems for offline testing."""
    from .voice_engine import FakeSTTEngine, FakeTTSEngine, VoiceSessionManager
    stt_engine = FakeSTTEngine(VoiceConfig(enabled=False))
    tts_engine = FakeTTSEngine(VoiceConfig(enabled=False))
    manager = VoiceSessionManager()
    # Note: engines are not automatically initialized here;
    # call manager.initialize() within an async context or run initialize() manually
    return manager, stt_engine, tts_engine

import asyncio
