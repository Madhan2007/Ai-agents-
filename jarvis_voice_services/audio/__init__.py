"""Local audio input/output capture, device discovery, VAD, permissions, and playback."""

from .capture import (
    FFmpegAudioCapture,
    FakeAudioCapture,
    SoundDeviceAudioCapture,
    create_audio_capture,
)
from .devices import (
    AudioDeviceManager,
    detect_audio_devices,
    select_device,
)
from .permissions import check_microphone_permission
from .playback import (
    FakeAudioPlayback,
    NativeAudioPlayback,
    create_audio_playback,
)
from .vad import EnergyVAD, compute_pcm_rms, generate_sine_pcm, generate_silence_pcm, pcm_to_wav_bytes

__all__ = [
    "AudioDeviceManager",
    "EnergyVAD",
    "FFmpegAudioCapture",
    "FakeAudioCapture",
    "FakeAudioPlayback",
    "NativeAudioPlayback",
    "SoundDeviceAudioCapture",
    "check_microphone_permission",
    "compute_pcm_rms",
    "create_audio_capture",
    "create_audio_playback",
    "detect_audio_devices",
    "generate_silence_pcm",
    "generate_sine_pcm",
    "pcm_to_wav_bytes",
    "select_device",
]
