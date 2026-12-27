"""Pure-Python Voice Activity Detection (VAD), noise floor handling, and PCM helpers.

Operates on 16-bit signed little-endian mono/stereo PCM bytes using only stdlib
so it runs reliably on Python 3.10-3.15 without C extensions or numpy.
"""

from __future__ import annotations

import array
import io
import math
import sys
import wave
from typing import Optional, Tuple

from ..config import VADConfig
from ..contracts import AudioChunk, AudioFormat, VADDecision


def _bytes_to_samples(pcm_bytes: bytes, sample_width_bytes: int = 2) -> array.array:
    if sample_width_bytes != 2:
        raise ValueError(f"Only 16-bit PCM (sample_width_bytes=2) is supported, got {sample_width_bytes}")
    usable = len(pcm_bytes) - (len(pcm_bytes) % 2)
    samples = array.array("h")
    samples.frombytes(pcm_bytes[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def compute_pcm_rms(pcm_bytes: bytes, sample_width_bytes: int = 2) -> float:
    """Compute normalized RMS amplitude in [0.0, 1.0] for 16-bit PCM audio."""
    if not pcm_bytes or len(pcm_bytes) < sample_width_bytes:
        return 0.0
    samples = _bytes_to_samples(pcm_bytes, sample_width_bytes)
    if not samples:
        return 0.0
    sum_sq = 0.0
    for s in samples:
        sum_sq += s * s
    rms = math.sqrt(sum_sq / len(samples)) / 32768.0
    return min(1.0, max(0.0, rms))


def compute_snr_db(rms: float, noise_floor: float) -> float:
    """Compute signal-to-noise ratio in decibels."""
    floor = max(noise_floor, 1e-6)
    signal = max(rms, 1e-6)
    return 20.0 * math.log10(signal / floor)


def apply_noise_gate(pcm_bytes: bytes, threshold_rms: float, sample_width_bytes: int = 2) -> bytes:
    """Attenuate a chunk to silence when its RMS energy falls below threshold."""
    if not pcm_bytes:
        return b""
    if compute_pcm_rms(pcm_bytes, sample_width_bytes) < threshold_rms:
        return b"\x00" * len(pcm_bytes)
    return pcm_bytes


def pcm_to_wav_bytes(pcm_bytes: bytes, audio_format: AudioFormat) -> bytes:
    """Wrap raw PCM bytes into an in-memory WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(audio_format.channels)
        wf.setsampwidth(audio_format.sample_width_bytes)
        wf.setframerate(audio_format.sample_rate_hz)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def generate_silence_pcm(duration_ms: int, audio_format: Optional[AudioFormat] = None) -> bytes:
    """Generate zeroed PCM silence bytes (useful for deterministic tests)."""
    fmt = audio_format or AudioFormat()
    num_frames = int(fmt.sample_rate_hz * (duration_ms / 1000.0))
    return b"\x00" * (num_frames * fmt.channels * fmt.sample_width_bytes)


def generate_sine_pcm(
    duration_ms: int,
    frequency_hz: float = 440.0,
    amplitude: float = 0.25,
    audio_format: Optional[AudioFormat] = None,
) -> bytes:
    """Generate a sine wave PCM buffer (useful for tests and benchmarks)."""
    fmt = audio_format or AudioFormat()
    num_frames = int(fmt.sample_rate_hz * (duration_ms / 1000.0))
    amp = max(0.0, min(1.0, amplitude)) * 32767.0
    samples = array.array("h")
    for i in range(num_frames):
        val = int(amp * math.sin(2.0 * math.pi * frequency_hz * i / fmt.sample_rate_hz))
        for _ in range(fmt.channels):
            samples.append(val)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes()


class EnergyVAD:
    """Adaptive RMS energy VAD with noise-floor estimation and silence endpointing."""

    def __init__(self, config: Optional[VADConfig] = None) -> None:
        self.config = config or VADConfig()
        self._noise_floor: float = self.config.energy_threshold / max(self.config.noise_floor_multiplier, 1.0)
        self._speech_detected: bool = False
        self._speech_ms: float = 0.0
        self._silence_ms: float = 0.0
        self._elapsed_ms: float = 0.0
        self._calibration_ms: float = 0.0
        self._calibration_samples: list[float] = []

    @property
    def noise_floor(self) -> float:
        return self._noise_floor

    @property
    def speech_detected(self) -> bool:
        return self._speech_detected

    def reset(self) -> None:
        self._noise_floor = self.config.energy_threshold / max(self.config.noise_floor_multiplier, 1.0)
        self._speech_detected = False
        self._speech_ms = 0.0
        self._silence_ms = 0.0
        self._elapsed_ms = 0.0
        self._calibration_ms = 0.0
        self._calibration_samples = []

    def calibrate_noise_floor(self, pcm_bytes: bytes, sample_width_bytes: int = 2) -> float:
        """Estimate background noise floor from a quiet preamble buffer."""
        rms = compute_pcm_rms(pcm_bytes, sample_width_bytes)
        self._noise_floor = max(rms, 0.0005)
        self._calibration_ms = float(self.config.noise_calibration_ms)
        return self._noise_floor

    def effective_threshold(self) -> float:
        adaptive = self._noise_floor * self.config.noise_floor_multiplier
        return max(self.config.energy_threshold, adaptive)

    def analyze(self, chunk: AudioChunk) -> VADDecision:
        """Analyze one audio chunk and determine speech state and endpoint stop."""
        duration_ms = chunk.duration_ms
        if duration_ms <= 0 and chunk.audio_format.bytes_per_second > 0:
            duration_ms = (len(chunk.data) / chunk.audio_format.bytes_per_second) * 1000.0

        rms = compute_pcm_rms(chunk.data, chunk.audio_format.sample_width_bytes)
        self._elapsed_ms += duration_ms

        # Adaptive initial noise floor calibration (only before speech starts)
        if not self._speech_detected and self._calibration_ms < self.config.noise_calibration_ms:
            self._calibration_samples.append(rms)
            self._calibration_ms += duration_ms
            if self._calibration_samples:
                # Use median-like lower half to avoid brief spikes biasing the floor upward.
                ordered = sorted(self._calibration_samples)
                self._noise_floor = max(ordered[len(ordered) // 2], 0.0005)

        threshold = self.effective_threshold()
        is_speech = rms >= threshold
        snr_db = compute_snr_db(rms, self._noise_floor)

        if is_speech:
            self._speech_ms += duration_ms
            self._silence_ms = 0.0
            if self._speech_ms >= self.config.min_speech_ms:
                self._speech_detected = True
        else:
            self._silence_ms += duration_ms
            # Slowly track steady background drift while idle.
            if not self._speech_detected and rms < threshold:
                self._noise_floor = max(0.0005, 0.9 * self._noise_floor + 0.1 * rms)

        should_stop = False
        stop_reason: Optional[str] = None
        if self.config.enabled:
            if self._speech_detected and self._silence_ms >= self.config.silence_duration_ms:
                should_stop = True
                stop_reason = "silence"
            elif not self._speech_detected and self._elapsed_ms >= self.config.pre_speech_timeout_sec * 1000.0:
                should_stop = True
                stop_reason = "no_speech_timeout"

        return VADDecision(
            is_speech=is_speech,
            rms_energy=rms,
            noise_floor=self._noise_floor,
            snr_db=snr_db,
            speech_duration_ms=self._speech_ms,
            silence_duration_ms=self._silence_ms,
            should_stop=should_stop,
            stop_reason=stop_reason,
        )

    def filter_chunk(self, chunk: AudioChunk) -> Tuple[AudioChunk, VADDecision]:
        """Analyze chunk and optionally apply noise gate."""
        decision = self.analyze(chunk)
        data = chunk.data
        if self.config.noise_gate_enabled and not decision.is_speech:
            data = b"\x00" * len(data)
        return (
            AudioChunk(
                data=data,
                audio_format=chunk.audio_format,
                timestamp_sec=chunk.timestamp_sec,
                duration_ms=chunk.duration_ms,
                sequence=chunk.sequence,
            ),
            decision,
        )
