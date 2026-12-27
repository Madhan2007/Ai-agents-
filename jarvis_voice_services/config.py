"""Typed configuration loading and validation for Voice and Desktop Services.

Supports TOML (Python 3.11+ via stdlib ``tomllib``) and JSON.
Enforces P0 safety defaults:
- Local processing only (paid cloud STT/TTS rejected).
- No raw microphone audio persistence by default.
- No camera/image/video/screen capture allowed.
- Voice is push-to-talk only (no always-on listener by default).
- Allowlisted applications only.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover - Python 3.10 fallback
    tomllib = None  # type: ignore[assignment]


ALLOWED_STT_BACKENDS = {"auto", "whisper_cpp", "faster_whisper", "fake"}
ALLOWED_TTS_BACKENDS = {"auto", "macos_say", "piper", "espeak_ng", "fake"}
FORBIDDEN_CLOUD_KEYWORDS = ("openai", "deepgram", "assemblyai", "elevenlabs", "azure", "aws_polly", "google_cloud")
FORBIDDEN_MODALITY_KEYS = {"camera", "image", "video", "screenshot", "screen_capture", "vision"}
SAFE_APP_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,47}$")
SHELL_META_RE = re.compile(r"[;&|`$<>]")


@dataclass
class AudioConfig:
    """Audio input/output capture settings."""

    input_device_id: Optional[str] = None  # None = system default
    output_device_id: Optional[str] = None  # None = system default
    sample_rate_hz: int = 16000
    channels: int = 1
    chunk_duration_ms: int = 100
    recording_timeout_sec: float = 15.0
    persist_raw_audio: bool = False  # NFR-02: never persist by default
    max_recovery_attempts: int = 2
    capture_backend: str = "auto"  # auto | ffmpeg | sounddevice | fake


@dataclass
class VADConfig:
    """Voice activity and silence detection settings."""

    enabled: bool = True
    energy_threshold: float = 0.015  # Normalized RMS (0.0..1.0)
    noise_floor_multiplier: float = 2.5
    min_speech_ms: int = 250
    silence_duration_ms: int = 1200
    pre_speech_timeout_sec: float = 6.0
    noise_calibration_ms: int = 300
    noise_gate_enabled: bool = True


@dataclass
class STTConfig:
    """Local speech-to-text settings."""

    backend: str = "auto"  # auto | whisper_cpp | faster_whisper | fake
    model_id: str = "base"  # tiny | base | small | medium | large-v3-turbo
    model_path: Optional[str] = None
    language: str = "en"  # en | ta | auto
    cpu_threads: int = 4
    compute_type: str = "int8"  # for faster-whisper
    beam_size: int = 1  # greedy/small beam for CPU friendliness
    confidence_review_threshold: float = 0.65
    unload_after_idle_sec: float = 300.0
    allow_remote_fallback: bool = False  # P0 hard rule: must remain False


@dataclass
class TTSConfig:
    """Local text-to-speech settings."""

    backend: str = "auto"  # auto | macos_say | piper | espeak_ng | fake
    voice_id: Optional[str] = None  # None = OS/locale default
    language: str = "en-US"
    rate_wpm: int = 180
    volume: float = 1.0
    muted: bool = False
    interruptible: bool = True
    max_queue_size: int = 16
    allow_remote_fallback: bool = False  # P0 hard rule: must remain False


@dataclass
class VoiceOrchestratorConfig:
    """Push-to-talk orchestration policy settings."""

    enabled: bool = False  # P0 safe default: opt-in when mic & model ready
    activation_mode: str = "push_to_talk"  # push_to_talk only in P0
    require_transcript_review: bool = False
    review_on_low_confidence: bool = True
    suspend_mic_during_tts: bool = True
    feedback_cooldown_ms: int = 250
    session_id: str = "voice-session-local"


@dataclass
class DesktopServicesConfig:
    """Desktop integration services settings."""

    tray_enabled: bool = True
    hotkeys_enabled: bool = True
    push_to_talk_hotkey: str = "Cmd+Shift+Space"
    stop_hotkey: str = "Escape"
    notifications_enabled: bool = True
    allow_app_launch: bool = True
    shutdown_timeout_sec: float = 5.0
    policy_tier: str = "R1"  # Max tier used for R1 reversible actions (app.open, notify)
    allowed_apps: Dict[str, Dict[str, Any]] = field(default_factory=dict)


@dataclass
class VoiceDesktopConfig:
    """Root configuration for JARVIS Voice and Desktop Services."""

    audio: AudioConfig = field(default_factory=AudioConfig)
    vad: VADConfig = field(default_factory=VADConfig)
    stt: STTConfig = field(default_factory=STTConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    orchestrator: VoiceOrchestratorConfig = field(default_factory=VoiceOrchestratorConfig)
    desktop: DesktopServicesConfig = field(default_factory=DesktopServicesConfig)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "VoiceDesktopConfig":
        # Reject forbidden perception modalities immediately.
        for key in raw:
            if key.lower() in FORBIDDEN_MODALITY_KEYS:
                raise ValueError(f"Forbidden modality in config: '{key}' (text and voice only)")

        def _build(dc_cls: type, section: Any) -> Any:
            if section is None:
                return dc_cls()
            if not isinstance(section, dict):
                raise ValueError(f"Section '{dc_cls.__name__}' must be a mapping")
            valid_fields = set(dc_cls.__dataclass_fields__.keys())
            unknown = set(section.keys()) - valid_fields
            if unknown:
                raise ValueError(f"Unknown keys in {dc_cls.__name__}: {sorted(unknown)}")
            return dc_cls(**section)

        return cls(
            audio=_build(AudioConfig, raw.get("audio")),
            vad=_build(VADConfig, raw.get("vad")),
            stt=_build(STTConfig, raw.get("stt")),
            tts=_build(TTSConfig, raw.get("tts")),
            orchestrator=_build(VoiceOrchestratorConfig, raw.get("orchestrator")),
            desktop=_build(DesktopServicesConfig, raw.get("desktop")),
        )


def validate_config(cfg: VoiceDesktopConfig) -> List[str]:
    """Validate configuration and return a list of human-readable errors (empty = valid)."""
    errors: List[str] = []

    # Audio checks
    if cfg.audio.sample_rate_hz not in (8000, 16000, 22050, 44100, 48000):
        errors.append(f"audio.sample_rate_hz unsupported: {cfg.audio.sample_rate_hz}")
    if cfg.audio.channels not in (1, 2):
        errors.append(f"audio.channels must be 1 or 2, got {cfg.audio.channels}")
    if not (10 <= cfg.audio.chunk_duration_ms <= 1000):
        errors.append("audio.chunk_duration_ms must be between 10 and 1000")
    if not (1.0 <= cfg.audio.recording_timeout_sec <= 120.0):
        errors.append("audio.recording_timeout_sec must be between 1.0 and 120.0")
    if cfg.audio.persist_raw_audio:
        errors.append("audio.persist_raw_audio must be False by default (NFR-02 privacy rule)")
    if cfg.audio.capture_backend not in {"auto", "ffmpeg", "sounddevice", "fake"}:
        errors.append(f"audio.capture_backend invalid: {cfg.audio.capture_backend}")
    if cfg.audio.max_recovery_attempts < 0 or cfg.audio.max_recovery_attempts > 5:
        errors.append("audio.max_recovery_attempts must be between 0 and 5")

    # VAD checks
    if not (0.0 < cfg.vad.energy_threshold < 1.0):
        errors.append("vad.energy_threshold must be between 0.0 and 1.0 (exclusive)")
    if cfg.vad.noise_floor_multiplier < 1.0:
        errors.append("vad.noise_floor_multiplier must be >= 1.0")
    if cfg.vad.silence_duration_ms < 200:
        errors.append("vad.silence_duration_ms must be >= 200")
    if cfg.vad.min_speech_ms < 50:
        errors.append("vad.min_speech_ms must be >= 50")
    if cfg.vad.pre_speech_timeout_sec < 1.0:
        errors.append("vad.pre_speech_timeout_sec must be >= 1.0")

    # STT checks
    stt_lower = cfg.stt.backend.lower()
    if any(k in stt_lower for k in FORBIDDEN_CLOUD_KEYWORDS):
        errors.append(f"stt.backend rejects paid cloud provider: {cfg.stt.backend}")
    elif stt_lower not in ALLOWED_STT_BACKENDS:
        errors.append(f"stt.backend invalid: {cfg.stt.backend}")
    if cfg.stt.allow_remote_fallback:
        errors.append("stt.allow_remote_fallback must be False (local STT only)")
    if not (1 <= cfg.stt.cpu_threads <= 64):
        errors.append("stt.cpu_threads must be between 1 and 64")
    if not (0.0 <= cfg.stt.confidence_review_threshold <= 1.0):
        errors.append("stt.confidence_review_threshold must be between 0.0 and 1.0")
    if cfg.stt.beam_size < 1 or cfg.stt.beam_size > 10:
        errors.append("stt.beam_size must be between 1 and 10")
    if cfg.stt.model_path is not None and ".." in cfg.stt.model_path.split(os.sep):
        errors.append("stt.model_path must not contain parent traversal segments")

    # TTS checks
    tts_lower = cfg.tts.backend.lower()
    if any(k in tts_lower for k in FORBIDDEN_CLOUD_KEYWORDS):
        errors.append(f"tts.backend rejects paid cloud provider: {cfg.tts.backend}")
    elif tts_lower not in ALLOWED_TTS_BACKENDS:
        errors.append(f"tts.backend invalid: {cfg.tts.backend}")
    if cfg.tts.allow_remote_fallback:
        errors.append("tts.allow_remote_fallback must be False (local TTS only)")
    if not (80 <= cfg.tts.rate_wpm <= 400):
        errors.append("tts.rate_wpm must be between 80 and 400")
    if not (0.0 <= cfg.tts.volume <= 1.0):
        errors.append("tts.volume must be between 0.0 and 1.0")
    if not (1 <= cfg.tts.max_queue_size <= 100):
        errors.append("tts.max_queue_size must be between 1 and 100")

    # Orchestrator checks
    if cfg.orchestrator.activation_mode not in {"push_to_talk"}:
        errors.append("orchestrator.activation_mode must be 'push_to_talk' in P0")
    if cfg.orchestrator.feedback_cooldown_ms < 0 or cfg.orchestrator.feedback_cooldown_ms > 5000:
        errors.append("orchestrator.feedback_cooldown_ms must be between 0 and 5000")

    # Desktop checks
    if cfg.desktop.shutdown_timeout_sec <= 0 or cfg.desktop.shutdown_timeout_sec > 60:
        errors.append("desktop.shutdown_timeout_sec must be in (0, 60]")
    if cfg.desktop.policy_tier not in {"R0", "R1", "R2", "R3"}:
        errors.append(f"desktop.policy_tier invalid: {cfg.desktop.policy_tier}")
    for app_id, entry in cfg.desktop.allowed_apps.items():
        if not SAFE_APP_ID_RE.match(app_id):
            errors.append(f"desktop.allowed_apps has invalid app_id: {app_id}")
        if not isinstance(entry, dict):
            errors.append(f"desktop.allowed_apps.{app_id} must be a mapping")
            continue
        for cmd_key in ("macos_app_name", "executable_path", "linux_command", "windows_executable"):
            val = entry.get(cmd_key)
            if isinstance(val, str) and SHELL_META_RE.search(val):
                errors.append(f"desktop.allowed_apps.{app_id}.{cmd_key} contains shell metacharacters")

    return errors


def load_config(path: Optional[str] = None) -> Tuple[VoiceDesktopConfig, List[str]]:
    """Load and validate configuration from a TOML or JSON file.

    Returns ``(config, validation_errors)``. If ``path`` is None, returns
    safe P0 defaults.
    """
    if path is None:
        cfg = VoiceDesktopConfig()
        return cfg, validate_config(cfg)

    expanded = os.path.expanduser(path)
    if not os.path.isfile(expanded):
        raise FileNotFoundError(f"Config file not found: {expanded}")

    lower = expanded.lower()
    if lower.endswith(".toml"):
        if tomllib is None:
            raise RuntimeError("TOML config requires Python 3.11+ (tomllib); use JSON on Python 3.10")
        with open(expanded, "rb") as fh:
            raw = tomllib.load(fh)
    elif lower.endswith(".json"):
        with open(expanded, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    else:
        raise ValueError(f"Unsupported config format (expected .toml or .json): {expanded}")

    if not isinstance(raw, dict):
        raise ValueError("Top-level configuration must be an object/table")

    cfg = VoiceDesktopConfig.from_dict(raw)
    return cfg, validate_config(cfg)


def save_config_json(cfg: VoiceDesktopConfig, path: str) -> None:
    """Persist validated configuration as JSON."""
    errors = validate_config(cfg)
    if errors:
        raise ValueError(f"Refusing to save invalid config: {'; '.join(errors)}")
    expanded = os.path.expanduser(path)
    os.makedirs(os.path.dirname(os.path.abspath(expanded)), exist_ok=True)
    with open(expanded, "w", encoding="utf-8") as fh:
        json.dump(cfg.to_dict(), fh, indent=2, sort_keys=True)
