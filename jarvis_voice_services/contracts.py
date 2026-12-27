"""Typed contracts and Protocols shared across Voice, Desktop Services, Core, and UI.

Design rules:
- Zero third-party imports (stdlib only).
- Zero imports from OpenCode, AGY, Groq, OpenRouter, or Gemini SDKs.
- Immutable DTOs where practical; JSON-serializable via ``to_dict()``.
- Text and voice only: no image, camera, video, or screen fields.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Literal, Optional, Protocol, Tuple


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str = "") -> str:
    """Generate a compact UUID4 identifier."""
    uid = uuid.uuid4().hex
    return f"{prefix}-{uid[:12]}" if prefix else str(uuid.uuid4())


# ── Session & State Enums ────────────────────────────────────────────────────

class VoiceSessionState(str, Enum):
    """Explicit voice pipeline lifecycle states."""

    IDLE = "idle"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    PROCESSING = "processing"
    SPEAKING = "speaking"
    CANCELLED = "cancelled"
    ERROR = "error"


class PermissionState(str, Enum):
    """Operating-system permission status."""

    GRANTED = "granted"
    DENIED = "denied"
    UNDETERMINED = "undetermined"
    RESTRICTED = "restricted"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


class STTBackendType(str, Enum):
    """Supported local speech-to-text backends."""

    WHISPER_CPP = "whisper_cpp"
    FASTER_WHISPER = "faster_whisper"
    FAKE = "fake"


class TTSBackendType(str, Enum):
    """Supported local text-to-speech backends."""

    MACOS_SAY = "macos_say"
    PIPER = "piper"
    ESPEAK_NG = "espeak_ng"
    FAKE = "fake"


class ServiceStatus(str, Enum):
    """Health state for diagnostics."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    DISABLED = "disabled"
    UNKNOWN = "unknown"


# ── Audio Contracts ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class AudioFormat:
    """Uncompressed PCM audio stream format."""

    sample_rate_hz: int = 16000
    channels: int = 1
    sample_width_bytes: int = 2  # 16-bit signed PCM

    @property
    def bytes_per_second(self) -> int:
        return self.sample_rate_hz * self.channels * self.sample_width_bytes

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AudioDevice:
    """Detected local audio input or output device."""

    device_id: str
    name: str
    kind: Literal["input", "output", "duplex"]
    channels: int = 1
    sample_rate_hz: int = 48000
    is_default: bool = False
    is_virtual: bool = False
    transport: str = "unknown"
    backend: str = "system"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AudioChunk:
    """Transient in-memory PCM audio chunk (never persisted by default)."""

    data: bytes
    audio_format: AudioFormat = field(default_factory=AudioFormat)
    timestamp_sec: float = 0.0
    duration_ms: float = 0.0
    sequence: int = 0


@dataclass(frozen=True)
class VADDecision:
    """Result of voice-activity / silence analysis for a chunk or buffer."""

    is_speech: bool
    rms_energy: float
    noise_floor: float
    snr_db: float
    speech_duration_ms: float
    silence_duration_ms: float
    should_stop: bool = False
    stop_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PermissionStatus:
    """Result of checking a local OS permission (e.g., microphone)."""

    permission: str
    state: PermissionState
    platform: str
    can_prompt: bool = False
    detail: str = ""
    remediation: str = ""
    checked_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["state"] = self.state.value
        return data


@dataclass(frozen=True)
class AudioCaptureResult:
    """Outcome of a single push-to-talk capture session.

    Note: ``pcm_bytes`` is transient and cleared on session end or error.
    """

    success: bool
    pcm_bytes: bytes = b""
    audio_format: AudioFormat = field(default_factory=AudioFormat)
    duration_ms: float = 0.0
    device_id: Optional[str] = None
    stopped_reason: str = "manual"  # manual|silence|timeout|cancelled|error
    speech_detected: bool = False
    peak_rms: float = 0.0
    noise_floor: float = 0.0
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    def to_summary_dict(self) -> Dict[str, Any]:
        """Return metadata summary without raw audio bytes (privacy safe)."""
        return {
            "success": self.success,
            "byte_length": len(self.pcm_bytes),
            "audio_format": self.audio_format.to_dict(),
            "duration_ms": round(self.duration_ms, 2),
            "device_id": self.device_id,
            "stopped_reason": self.stopped_reason,
            "speech_detected": self.speech_detected,
            "peak_rms": round(self.peak_rms, 5),
            "noise_floor": round(self.noise_floor, 5),
            "error_code": self.error_code,
            "error_message": self.error_message,
        }


# ── STT Contracts ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class STTModelInfo:
    """Metadata and license provenance for a local STT model."""

    model_id: str
    backend: STTBackendType
    family: str
    size_label: str  # tiny, base, small, medium, large-v3-turbo
    estimated_ram_mb: int
    estimated_disk_mb: int
    languages: Tuple[str, ...] = ("en",)
    supports_tamil: bool = False
    license: str = "MIT"
    source_url: str = ""
    quantization: str = "int8/q5_0"
    local_path: Optional[str] = None
    is_downloaded: bool = False

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["backend"] = self.backend.value
        data["languages"] = list(self.languages)
        return data


@dataclass(frozen=True)
class TranscriptSegment:
    """Timed segment of a transcription result."""

    start_ms: int
    end_ms: int
    text: str
    confidence: Optional[float] = None
    no_speech_prob: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TranscriptResult:
    """Result returned by a local STT provider."""

    success: bool
    text: str = ""
    language: Optional[str] = None
    language_confidence: Optional[float] = None
    confidence: Optional[float] = None  # 0.0..1.0 when backend provides it
    segments: Tuple[TranscriptSegment, ...] = ()
    backend: str = "unknown"
    model_id: str = "unknown"
    latency_ms: float = 0.0
    audio_duration_ms: float = 0.0
    rtf: Optional[float] = None  # real-time factor = latency / audio_duration
    needs_review: bool = False
    review_reason: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["segments"] = [s.to_dict() for s in self.segments]
        return data


# ── TTS Contracts ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TTSVoiceInfo:
    """Metadata for an available local TTS voice."""

    voice_id: str
    name: str
    locale: str
    backend: TTSBackendType
    gender: Optional[str] = None
    sample_phrase: str = ""
    license: str = "OS-provided"
    is_default: bool = False

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["backend"] = self.backend.value
        return data


@dataclass(frozen=True)
class TTSRequest:
    """Structured speech synthesis and playback request."""

    text: str
    voice_id: Optional[str] = None
    language: Optional[str] = None
    rate_wpm: int = 180
    volume: float = 1.0  # 0.0..1.0
    output_device_id: Optional[str] = None
    priority: int = 0
    interruptible: bool = True
    request_id: str = field(default_factory=lambda: new_id("tts"))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TTSResult:
    """Outcome of a TTS synthesis/playback request."""

    success: bool
    request_id: str
    backend: str
    voice_id: Optional[str] = None
    cancelled: bool = False
    latency_ms: float = 0.0
    first_audio_ms: Optional[float] = None
    chars_spoken: int = 0
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SpeechQueueItem:
    """Queued utterance managed by the speech queue."""

    request: TTSRequest
    enqueued_at: str = field(default_factory=utc_now_iso)
    status: Literal["queued", "speaking", "completed", "cancelled", "failed"] = "queued"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "request": self.request.to_dict(),
            "enqueued_at": self.enqueued_at,
            "status": self.status,
        }


# ── Core Integration Contracts ───────────────────────────────────────────────

@dataclass(frozen=True)
class CoreRequest:
    """Normalized request sent from the voice pipeline to JARVIS Core."""

    text: str
    source: Literal["voice", "typed"] = "voice"
    session_id: str = "voice-session-local"
    task_id: str = field(default_factory=lambda: new_id("task"))
    language: Optional[str] = None
    transcript_confidence: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CoreResponse:
    """Normalized response returned by JARVIS Core."""

    success: bool
    task_id: str
    response_text: str
    route: str = "local"
    intent: str = "NONE"
    status: str = "OK"
    execution_time_ms: float = 0.0
    requires_approval: bool = False
    speak_response: bool = True
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ── Orchestrator Event & Turn Result ─────────────────────────────────────────

@dataclass(frozen=True)
class VoiceSessionEvent:
    """Structured event emitted on every voice pipeline state change."""

    session_id: str
    state: VoiceSessionState
    previous_state: VoiceSessionState
    seq: int
    timestamp: str = field(default_factory=utc_now_iso)
    reason: str = ""
    transcript: Optional[str] = None
    error_code: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["state"] = self.state.value
        data["previous_state"] = self.previous_state.value
        return data


@dataclass(frozen=True)
class VoiceTurnResult:
    """Complete record of one push-to-talk voice interaction turn."""

    session_id: str
    final_state: VoiceSessionState
    success: bool
    capture: Optional[Dict[str, Any]] = None  # metadata summary only (no raw audio)
    transcript: Optional[TranscriptResult] = None
    core_response: Optional[CoreResponse] = None
    tts_result: Optional[TTSResult] = None
    review_accepted: bool = True
    cancelled: bool = False
    total_latency_ms: float = 0.0
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "final_state": self.final_state.value,
            "success": self.success,
            "capture": self.capture,
            "transcript": self.transcript.to_dict() if self.transcript else None,
            "core_response": self.core_response.to_dict() if self.core_response else None,
            "tts_result": self.tts_result.to_dict() if self.tts_result else None,
            "review_accepted": self.review_accepted,
            "cancelled": self.cancelled,
            "total_latency_ms": round(self.total_latency_ms, 2),
            "error_code": self.error_code,
            "error_message": self.error_message,
            "timestamp": self.timestamp,
        }


# ── Desktop Services Contracts ───────────────────────────────────────────────

@dataclass(frozen=True)
class HardwareProfile:
    """Detected host OS, CPU, RAM, and accelerator profile."""

    os_name: str
    os_version: str
    machine_arch: str
    cpu_model: str
    cpu_cores: int
    ram_total_mb: int
    ram_available_mb: Optional[int]
    python_version: str
    is_apple_silicon: bool = False
    gpu_summary: str = "unknown"
    available_binaries: Dict[str, Optional[str]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CompatibilityCheck:
    """Single hardware/runtime compatibility verdict."""

    component: str
    compatible: bool
    status: ServiceStatus
    summary: str
    recommendation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        return data


@dataclass(frozen=True)
class ActionReceipt:
    """Audit receipt for a policy-brokered desktop action."""

    receipt_id: str
    task_id: str
    effect_id: str
    scope: str
    allowed: bool
    executed: bool
    policy_tier: str
    outcome: str  # APPLIED | NOT_APPLIED | DENIED | UNKNOWN
    detail: str = ""
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AppAllowlistEntry:
    """Allowlisted local desktop application definition."""

    app_id: str
    display_name: str
    aliases: Tuple[str, ...] = ()
    macos_app_name: Optional[str] = None
    executable_path: Optional[str] = None
    linux_command: Optional[str] = None
    windows_executable: Optional[str] = None
    scope: str = "registered_app"
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["aliases"] = list(self.aliases)
        return data


@dataclass(frozen=True)
class LaunchRequest:
    """Request to launch an allowlisted local application."""

    app_id: str
    task_id: str = field(default_factory=lambda: new_id("task"))
    source: Literal["typed", "voice", "ui", "tray"] = "typed"
    args: Tuple[str, ...] = ()
    grant_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["args"] = list(self.args)
        return data


@dataclass(frozen=True)
class LaunchResult:
    """Verified outcome of an application launch attempt."""

    success: bool
    app_id: str
    display_name: str
    outcome: str  # APPLIED | NOT_APPLIED | DENIED | UNKNOWN
    pid: Optional[int] = None
    receipt: Optional[ActionReceipt] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["receipt"] = self.receipt.to_dict() if self.receipt else None
        return data


@dataclass(frozen=True)
class NotificationRequest:
    """Request to display a local desktop notification."""

    title: str
    message: str
    subtitle: Optional[str] = None
    urgency: Literal["low", "normal", "critical"] = "normal"
    sound: bool = False
    task_id: str = field(default_factory=lambda: new_id("notify"))
    grant_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class NotificationResult:
    """Outcome of a desktop notification dispatch."""

    success: bool
    backend: str
    outcome: str  # APPLIED | NOT_APPLIED | DENIED | UNKNOWN
    receipt: Optional[ActionReceipt] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["receipt"] = self.receipt.to_dict() if self.receipt else None
        return data


@dataclass(frozen=True)
class HotkeyBinding:
    """Global keyboard shortcut registration descriptor."""

    binding_id: str
    shortcut: str  # e.g. "Cmd+Shift+Space" / "Ctrl+Alt+Space"
    action: str  # e.g. "push_to_talk.toggle", "voice.stop", "ui.show"
    enabled: bool = True
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TrayMenuItem:
    """Menu item exposed by the system tray service."""

    item_id: str
    label: str
    action: str
    enabled: bool = True
    checked: Optional[bool] = None
    separator_after: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TrayState:
    """Current snapshot of the system tray icon and menu."""

    voice_state: VoiceSessionState = VoiceSessionState.IDLE
    tooltip: str = "JARVIS — Ready"
    microphone_active: bool = False
    muted: bool = False
    backend_connected: bool = False
    menu_items: Tuple[TrayMenuItem, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "voice_state": self.voice_state.value,
            "tooltip": self.tooltip,
            "microphone_active": self.microphone_active,
            "muted": self.muted,
            "backend_connected": self.backend_connected,
            "menu_items": [item.to_dict() for item in self.menu_items],
        }


# ── Diagnostics & UI Snapshot Contracts ──────────────────────────────────────

@dataclass(frozen=True)
class ModelSetupStatus:
    """Download/installation readiness for a local speech model."""

    backend: STTBackendType
    model_id: str
    installed: bool
    local_path: Optional[str] = None
    size_mb: Optional[float] = None
    download_required: bool = True
    setup_command: str = ""
    license: str = "MIT"
    languages: Tuple[str, ...] = ("en",)
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["backend"] = self.backend.value
        data["languages"] = list(self.languages)
        return data


@dataclass(frozen=True)
class ServiceHealth:
    """Health report for a single desktop or voice subsystem."""

    name: str
    status: ServiceStatus
    detail: str = ""
    latency_ms: Optional[float] = None
    capabilities: Tuple[str, ...] = ()
    checked_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        data["capabilities"] = list(self.capabilities)
        return data


@dataclass(frozen=True)
class VoiceAvailability:
    """High-level summary of local voice readiness for the UI."""

    voice_enabled: bool
    input_available: bool
    stt_available: bool
    tts_available: bool
    permission_state: PermissionState
    active_stt_backend: Optional[str]
    active_tts_backend: Optional[str]
    default_input_device: Optional[str]
    default_output_device: Optional[str]
    text_fallback_ready: bool = True
    blockers: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["permission_state"] = self.permission_state.value
        data["blockers"] = list(self.blockers)
        return data


@dataclass(frozen=True)
class DiagnosticsSnapshot:
    """Typed payload consumed by the separate Desktop UI and CLI doctor."""

    generated_at: str
    hardware: HardwareProfile
    compatibility: Tuple[CompatibilityCheck, ...]
    voice_availability: VoiceAvailability
    input_devices: Tuple[AudioDevice, ...]
    output_devices: Tuple[AudioDevice, ...]
    tts_voices: Tuple[TTSVoiceInfo, ...]
    models: Tuple[ModelSetupStatus, ...]
    services: Tuple[ServiceHealth, ...]
    excluded_inputs: Tuple[str, ...] = ("camera", "image", "video", "screen_capture")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "hardware": self.hardware.to_dict(),
            "compatibility": [c.to_dict() for c in self.compatibility],
            "voice_availability": self.voice_availability.to_dict(),
            "input_devices": [d.to_dict() for d in self.input_devices],
            "output_devices": [d.to_dict() for d in self.output_devices],
            "tts_voices": [v.to_dict() for v in self.tts_voices],
            "models": [m.to_dict() for m in self.models],
            "services": [s.to_dict() for s in self.services],
            "excluded_inputs": list(self.excluded_inputs),
        }


# ── Protocols (Dependency Inversion Ports) ───────────────────────────────────

class AudioCaptureProtocol(Protocol):
    """Port for local push-to-talk audio capture."""

    def capture(
        self,
        *,
        device_id: Optional[str] = None,
        max_duration_sec: float = 15.0,
        stop_event: Any = None,
        on_chunk: Optional[Callable[[AudioChunk], Optional[bool]]] = None,
    ) -> AudioCaptureResult: ...

    def cancel(self) -> None: ...


class AudioPlaybackProtocol(Protocol):
    """Port for interruptible local audio playback."""

    def play_file(
        self,
        file_path: str,
        *,
        device_id: Optional[str] = None,
        volume: float = 1.0,
        stop_event: Any = None,
    ) -> Tuple[bool, Optional[str]]: ...

    def stop(self) -> None: ...


class VADProtocol(Protocol):
    """Port for voice activity and silence detection."""

    def reset(self) -> None: ...

    def calibrate_noise_floor(self, pcm_bytes: bytes, sample_width_bytes: int = 2) -> float: ...

    def analyze(self, chunk: AudioChunk) -> VADDecision: ...


class STTProviderProtocol(Protocol):
    """Port for local speech-to-text inference."""

    @property
    def backend_name(self) -> str: ...

    @property
    def model_id(self) -> str: ...

    @property
    def is_loaded(self) -> bool: ...

    def is_available(self) -> bool: ...

    def load(self) -> Tuple[bool, Optional[str]]: ...

    def unload(self) -> None: ...

    def transcribe(
        self,
        pcm_bytes: bytes,
        *,
        audio_format: AudioFormat,
        language: Optional[str] = None,
        cancel_event: Any = None,
    ) -> TranscriptResult: ...


class TTSProviderProtocol(Protocol):
    """Port for local text-to-speech synthesis and playback."""

    @property
    def backend_name(self) -> str: ...

    def is_available(self) -> bool: ...

    def list_voices(self) -> List[TTSVoiceInfo]: ...

    def synthesize_and_speak(
        self,
        request: TTSRequest,
        *,
        cancel_event: Any = None,
    ) -> TTSResult: ...

    def stop(self) -> None: ...


class CoreBackendProtocol(Protocol):
    """Port connecting the voice pipeline to JARVIS Core."""

    async def process_request(self, request: CoreRequest) -> CoreResponse: ...

    def get_status(self) -> Dict[str, Any]: ...


class PolicyBrokerProtocol(Protocol):
    """Port ensuring all desktop actions pass through JARVIS security policy."""

    def authorize_and_record(
        self,
        *,
        effect_id: str,
        scope: str,
        task_id: str,
        args: Dict[str, Any],
        grant_id: Optional[str] = None,
    ) -> ActionReceipt: ...
