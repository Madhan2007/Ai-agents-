"""Local push-to-talk audio capture adapters.

Adapters:
- ``FFmpegAudioCapture``: uses ``ffmpeg`` (avfoundation/alsa/dshow) streaming
  raw PCM to stdout (never persisted to disk). Includes retry/recovery and
  clean subprocess termination.
- ``SoundDeviceAudioCapture``: optional adapter if ``sounddevice`` is installed.
- ``FakeAudioCapture``: deterministic offline adapter for automated tests.
"""

from __future__ import annotations

import logging
import platform
import shutil
import subprocess
import threading
import time
from typing import Callable, List, Optional, Sequence

from ..config import AudioConfig
from ..contracts import AudioCaptureProtocol, AudioCaptureResult, AudioChunk, AudioFormat
from .devices import AudioDeviceManager
from .vad import EnergyVAD, compute_pcm_rms

logger = logging.getLogger(__name__)


def _build_ffmpeg_capture_cmd(
    ffmpeg_bin: str,
    *,
    device_id: Optional[str],
    audio_format: AudioFormat,
) -> List[str]:
    system = platform.system()
    cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-nostdin"]

    if system == "Darwin":
        av_index = "0"
        if device_id and device_id.startswith("avfoundation:"):
            av_index = device_id.split(":", 1)[1]
        elif device_id and device_id.isdigit():
            av_index = device_id
        # ":<index>" captures AUDIO ONLY (no video/camera device).
        cmd += ["-f", "avfoundation", "-i", f":{av_index}"]
    elif system == "Linux":
        target = "default"
        if device_id and device_id.startswith("alsa:"):
            target = device_id.split(":", 1)[1]
        cmd += ["-f", "alsa", "-i", target]
    elif system == "Windows":
        target = device_id or "default"
        cmd += ["-f", "dshow", "-i", f"audio={target}"]
    else:
        raise RuntimeError(f"Unsupported OS for ffmpeg audio capture: {system}")

    cmd += [
        "-vn",  # double-guarantee no video stream
        "-ac", str(audio_format.channels),
        "-ar", str(audio_format.sample_rate_hz),
        "-f", "s16le",
        "-acodec", "pcm_s16le",
        "pipe:1",
    ]
    return cmd


class FFmpegAudioCapture:
    """Capture audio from a local microphone via ffmpeg stdout pipe."""

    def __init__(
        self,
        config: Optional[AudioConfig] = None,
        vad: Optional[EnergyVAD] = None,
        device_manager: Optional[AudioDeviceManager] = None,
    ) -> None:
        self.config = config or AudioConfig()
        self.vad = vad
        self.device_manager = device_manager or AudioDeviceManager()
        self._cancel_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[bytes]] = None

    def is_available(self) -> bool:
        return shutil.which("ffmpeg") is not None

    def cancel(self) -> None:
        self._cancel_event.set()
        with self._proc_lock:
            proc = self._active_proc
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass

    def capture(
        self,
        *,
        device_id: Optional[str] = None,
        max_duration_sec: float = 15.0,
        stop_event: Optional[threading.Event] = None,
        on_chunk: Optional[Callable[[AudioChunk], Optional[bool]]] = None,
    ) -> AudioCaptureResult:
        self._cancel_event.clear()
        audio_format = AudioFormat(
            sample_rate_hz=self.config.sample_rate_hz,
            channels=self.config.channels,
            sample_width_bytes=2,
        )
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            return AudioCaptureResult(
                success=False,
                audio_format=audio_format,
                stopped_reason="error",
                error_code="FFMPEG_MISSING",
                error_message="ffmpeg binary not found on PATH.",
            )

        selected_id = device_id if device_id is not None else self.config.input_device_id
        resolved, err = self.device_manager.resolve_input(selected_id)
        if err or resolved is None:
            return AudioCaptureResult(
                success=False,
                audio_format=audio_format,
                device_id=selected_id,
                stopped_reason="error",
                error_code="DEVICE_UNAVAILABLE",
                error_message=err or "No microphone available.",
            )

        attempts = max(1, self.config.max_recovery_attempts + 1)
        last_error_code = "CAPTURE_ERROR"
        last_error_msg = "Audio capture failed."

        for attempt in range(1, attempts + 1):
            if self._is_cancelled(stop_event):
                return AudioCaptureResult(
                    success=False,
                    audio_format=audio_format,
                    device_id=resolved.device_id,
                    stopped_reason="cancelled",
                    error_code="CANCELLED",
                    error_message="Audio capture cancelled before start.",
                )

            result = self._capture_once(
                ffmpeg_bin=ffmpeg_bin,
                resolved_device_id=resolved.device_id,
                audio_format=audio_format,
                max_duration_sec=max_duration_sec,
                stop_event=stop_event,
                on_chunk=on_chunk,
            )
            if result.success or result.stopped_reason == "cancelled":
                return result

            last_error_code = result.error_code or "CAPTURE_ERROR"
            last_error_msg = result.error_message or "Audio capture failed."
            if last_error_code in {"PERMISSION_DENIED", "UNSUPPORTED_OS"}:
                return result
            if attempt < attempts:
                logger.warning(
                    "Audio capture attempt %d/%d failed (%s); retrying...",
                    attempt,
                    attempts,
                    last_error_code,
                )
                time.sleep(0.2)

        return AudioCaptureResult(
            success=False,
            audio_format=audio_format,
            device_id=resolved.device_id,
            stopped_reason="error",
            error_code=last_error_code,
            error_message=last_error_msg,
        )

    def _is_cancelled(self, stop_event: Optional[threading.Event]) -> bool:
        return self._cancel_event.is_set() or (stop_event is not None and stop_event.is_set())

    def _capture_once(
        self,
        *,
        ffmpeg_bin: str,
        resolved_device_id: str,
        audio_format: AudioFormat,
        max_duration_sec: float,
        stop_event: Optional[threading.Event],
        on_chunk: Optional[Callable[[AudioChunk], Optional[bool]]],
    ) -> AudioCaptureResult:
        try:
            cmd = _build_ffmpeg_capture_cmd(
                ffmpeg_bin,
                device_id=resolved_device_id,
                audio_format=audio_format,
            )
        except RuntimeError as exc:
            return AudioCaptureResult(
                success=False,
                audio_format=audio_format,
                device_id=resolved_device_id,
                stopped_reason="error",
                error_code="UNSUPPORTED_OS",
                error_message=str(exc),
            )

        chunk_bytes = max(
            audio_format.sample_width_bytes * audio_format.channels,
            int(audio_format.bytes_per_second * (self.config.chunk_duration_ms / 1000.0)),
        )
        # Align to frame size
        frame_size = audio_format.sample_width_bytes * audio_format.channels
        chunk_bytes = (chunk_bytes // frame_size) * frame_size

        if self.vad is not None:
            self.vad.reset()

        collected = bytearray()
        peak_rms = 0.0
        speech_detected = False
        stopped_reason = "timeout"
        started = time.monotonic()
        seq = 0

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                shell=False,
            )
        except OSError as exc:
            return AudioCaptureResult(
                success=False,
                audio_format=audio_format,
                device_id=resolved_device_id,
                stopped_reason="error",
                error_code="CAPTURE_START_FAILED",
                error_message=str(exc),
            )

        with self._proc_lock:
            self._active_proc = proc

        try:
            assert proc.stdout is not None
            while True:
                elapsed = time.monotonic() - started
                if self._cancel_event.is_set():
                    stopped_reason = "cancelled"
                    break
                if stop_event is not None and stop_event.is_set():
                    stopped_reason = "manual" if collected else "cancelled"
                    break
                if elapsed >= max_duration_sec:
                    stopped_reason = "timeout"
                    break

                raw = proc.stdout.read(chunk_bytes)
                if not raw:
                    if proc.poll() is not None:
                        stderr = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace").strip()
                        if not collected:
                            lower = stderr.lower()
                            code = "PERMISSION_DENIED" if ("permission" in lower or "not authorized" in lower) else "CAPTURE_STREAM_ERROR"
                            return AudioCaptureResult(
                                success=False,
                                audio_format=audio_format,
                                device_id=resolved_device_id,
                                stopped_reason="error",
                                error_code=code,
                                error_message=stderr[:300] or f"ffmpeg exited with code {proc.returncode}",
                            )
                        stopped_reason = "stream_end"
                        break
                    continue

                chunk_dur_ms = (len(raw) / audio_format.bytes_per_second) * 1000.0
                rms = compute_pcm_rms(raw, audio_format.sample_width_bytes)
                peak_rms = max(peak_rms, rms)
                chunk = AudioChunk(
                    data=raw,
                    audio_format=audio_format,
                    timestamp_sec=elapsed,
                    duration_ms=chunk_dur_ms,
                    sequence=seq,
                )
                seq += 1

                if self.vad is not None:
                    filtered_chunk, decision = self.vad.filter_chunk(chunk)
                    collected.extend(filtered_chunk.data)
                    if decision.is_speech:
                        speech_detected = True
                    if on_chunk is not None and on_chunk(filtered_chunk) is False:
                        stopped_reason = "manual"
                        break
                    if decision.should_stop:
                        stopped_reason = decision.stop_reason or "silence"
                        break
                else:
                    collected.extend(raw)
                    if rms > 0.015:
                        speech_detected = True
                    if on_chunk is not None and on_chunk(chunk) is False:
                        stopped_reason = "manual"
                        break
        finally:
            self._terminate_proc(proc)
            with self._proc_lock:
                self._active_proc = None

        duration_ms = (len(collected) / audio_format.bytes_per_second) * 1000.0 if audio_format.bytes_per_second else 0.0
        noise_floor = self.vad.noise_floor if self.vad is not None else 0.0
        return AudioCaptureResult(
            success=(stopped_reason != "cancelled"),
            pcm_bytes=bytes(collected) if stopped_reason != "cancelled" else b"",
            audio_format=audio_format,
            duration_ms=duration_ms,
            device_id=resolved_device_id,
            stopped_reason=stopped_reason,
            speech_detected=speech_detected,
            peak_rms=peak_rms,
            noise_floor=noise_floor,
            error_code="CANCELLED" if stopped_reason == "cancelled" else None,
            error_message="Capture cancelled." if stopped_reason == "cancelled" else None,
        )

    @staticmethod
    def _terminate_proc(proc: subprocess.Popen[bytes]) -> None:
        if proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=1.0)
            except OSError:
                pass
        except OSError:
            pass


class SoundDeviceAudioCapture:
    """Optional PortAudio capture adapter when ``sounddevice`` is installed."""

    def __init__(self, config: Optional[AudioConfig] = None, vad: Optional[EnergyVAD] = None) -> None:
        self.config = config or AudioConfig()
        self.vad = vad
        self._cancel_event = threading.Event()

    def is_available(self) -> bool:
        try:
            import sounddevice  # type: ignore[import-not-found]  # noqa: F401
            return True
        except Exception:
            return False

    def cancel(self) -> None:
        self._cancel_event.set()

    def capture(
        self,
        *,
        device_id: Optional[str] = None,
        max_duration_sec: float = 15.0,
        stop_event: Optional[threading.Event] = None,
        on_chunk: Optional[Callable[[AudioChunk], Optional[bool]]] = None,
    ) -> AudioCaptureResult:
        audio_format = AudioFormat(
            sample_rate_hz=self.config.sample_rate_hz,
            channels=self.config.channels,
            sample_width_bytes=2,
        )
        try:
            import sounddevice as sd  # type: ignore[import-not-found]
        except Exception:
            return AudioCaptureResult(
                success=False,
                audio_format=audio_format,
                stopped_reason="error",
                error_code="SOUNDDEVICE_MISSING",
                error_message="Optional dependency 'sounddevice' is not installed.",
            )

        self._cancel_event.clear()
        if self.vad is not None:
            self.vad.reset()

        dev_index: Optional[int] = None
        if device_id and device_id.startswith("sounddevice:"):
            try:
                dev_index = int(device_id.split(":", 1)[1])
            except ValueError:
                return AudioCaptureResult(
                    success=False,
                    audio_format=audio_format,
                    device_id=device_id,
                    stopped_reason="error",
                    error_code="INVALID_DEVICE_ID",
                    error_message=f"Invalid sounddevice ID: {device_id}",
                )

        block_frames = max(1, int(audio_format.sample_rate_hz * (self.config.chunk_duration_ms / 1000.0)))
        collected = bytearray()
        peak_rms = 0.0
        speech_detected = False
        stopped_reason = "timeout"
        started = time.monotonic()
        seq = 0

        try:
            with sd.RawInputStream(
                samplerate=audio_format.sample_rate_hz,
                channels=audio_format.channels,
                dtype="int16",
                device=dev_index,
                blocksize=block_frames,
            ) as stream:
                while True:
                    elapsed = time.monotonic() - started
                    if self._cancel_event.is_set():
                        stopped_reason = "cancelled"
                        break
                    if stop_event is not None and stop_event.is_set():
                        stopped_reason = "manual" if collected else "cancelled"
                        break
                    if elapsed >= max_duration_sec:
                        stopped_reason = "timeout"
                        break

                    data, _overflow = stream.read(block_frames)
                    raw = bytes(data)
                    rms = compute_pcm_rms(raw, audio_format.sample_width_bytes)
                    peak_rms = max(peak_rms, rms)
                    chunk = AudioChunk(
                        data=raw,
                        audio_format=audio_format,
                        timestamp_sec=elapsed,
                        duration_ms=float(self.config.chunk_duration_ms),
                        sequence=seq,
                    )
                    seq += 1
                    if self.vad is not None:
                        filtered_chunk, decision = self.vad.filter_chunk(chunk)
                        collected.extend(filtered_chunk.data)
                        if decision.is_speech:
                            speech_detected = True
                        if on_chunk is not None and on_chunk(filtered_chunk) is False:
                            stopped_reason = "manual"
                            break
                        if decision.should_stop:
                            stopped_reason = decision.stop_reason or "silence"
                            break
                    else:
                        collected.extend(raw)
                        if rms > 0.015:
                            speech_detected = True
                        if on_chunk is not None and on_chunk(chunk) is False:
                            stopped_reason = "manual"
                            break
        except Exception as exc:
            return AudioCaptureResult(
                success=False,
                audio_format=audio_format,
                device_id=device_id,
                stopped_reason="error",
                error_code="SOUNDDEVICE_ERROR",
                error_message=str(exc),
            )

        duration_ms = (len(collected) / audio_format.bytes_per_second) * 1000.0
        return AudioCaptureResult(
            success=(stopped_reason != "cancelled"),
            pcm_bytes=bytes(collected) if stopped_reason != "cancelled" else b"",
            audio_format=audio_format,
            duration_ms=duration_ms,
            device_id=device_id,
            stopped_reason=stopped_reason,
            speech_detected=speech_detected,
            peak_rms=peak_rms,
            noise_floor=self.vad.noise_floor if self.vad is not None else 0.0,
            error_code="CANCELLED" if stopped_reason == "cancelled" else None,
        )


class FakeAudioCapture:
    """Deterministic fake audio capture adapter for automated offline tests."""

    def __init__(
        self,
        chunks: Optional[Sequence[bytes]] = None,
        *,
        audio_format: Optional[AudioFormat] = None,
        vad: Optional[EnergyVAD] = None,
        fail_attempts: int = 0,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        chunk_delay_sec: float = 0.0,
    ) -> None:
        self.chunks = list(chunks) if chunks is not None else []
        self.audio_format = audio_format or AudioFormat()
        self.vad = vad
        self.fail_attempts = fail_attempts
        self.error_code = error_code
        self.error_message = error_message
        self.chunk_delay_sec = chunk_delay_sec
        self.attempt_count = 0
        self._cancel_event = threading.Event()

    def is_available(self) -> bool:
        return True

    def cancel(self) -> None:
        self._cancel_event.set()

    def capture(
        self,
        *,
        device_id: Optional[str] = None,
        max_duration_sec: float = 15.0,
        stop_event: Optional[threading.Event] = None,
        on_chunk: Optional[Callable[[AudioChunk], Optional[bool]]] = None,
    ) -> AudioCaptureResult:
        self._cancel_event.clear()
        self.attempt_count += 1

        if self.attempt_count <= self.fail_attempts:
            return AudioCaptureResult(
                success=False,
                audio_format=self.audio_format,
                device_id=device_id or "fake:mic0",
                stopped_reason="error",
                error_code=self.error_code or "DEVICE_ERROR",
                error_message=self.error_message or "Simulated microphone failure",
            )

        if self.vad is not None:
            self.vad.reset()

        collected = bytearray()
        peak_rms = 0.0
        speech_detected = False
        stopped_reason = "manual"
        elapsed_ms = 0.0

        for seq, raw in enumerate(self.chunks):
            if self._cancel_event.is_set():
                stopped_reason = "cancelled"
                break
            if stop_event is not None and stop_event.is_set():
                stopped_reason = "manual" if collected else "cancelled"
                break
            if elapsed_ms >= max_duration_sec * 1000.0:
                stopped_reason = "timeout"
                break

            if self.chunk_delay_sec > 0:
                time.sleep(self.chunk_delay_sec)

            dur_ms = (len(raw) / self.audio_format.bytes_per_second) * 1000.0 if self.audio_format.bytes_per_second else 0.0
            rms = compute_pcm_rms(raw, self.audio_format.sample_width_bytes)
            peak_rms = max(peak_rms, rms)
            chunk = AudioChunk(
                data=raw,
                audio_format=self.audio_format,
                timestamp_sec=elapsed_ms / 1000.0,
                duration_ms=dur_ms,
                sequence=seq,
            )
            elapsed_ms += dur_ms

            if self.vad is not None:
                filtered_chunk, decision = self.vad.filter_chunk(chunk)
                collected.extend(filtered_chunk.data)
                if decision.is_speech:
                    speech_detected = True
                if on_chunk is not None and on_chunk(filtered_chunk) is False:
                    stopped_reason = "manual"
                    break
                if decision.should_stop:
                    stopped_reason = decision.stop_reason or "silence"
                    break
            else:
                collected.extend(raw)
                if rms > 0.015:
                    speech_detected = True
                if on_chunk is not None and on_chunk(chunk) is False:
                    stopped_reason = "manual"
                    break

        duration_ms = (len(collected) / self.audio_format.bytes_per_second) * 1000.0 if self.audio_format.bytes_per_second else 0.0
        return AudioCaptureResult(
            success=(stopped_reason != "cancelled"),
            pcm_bytes=bytes(collected) if stopped_reason != "cancelled" else b"",
            audio_format=self.audio_format,
            duration_ms=duration_ms,
            device_id=device_id or "fake:mic0",
            stopped_reason=stopped_reason,
            speech_detected=speech_detected,
            peak_rms=peak_rms,
            noise_floor=self.vad.noise_floor if self.vad is not None else 0.0,
            error_code="CANCELLED" if stopped_reason == "cancelled" else None,
            error_message="Capture cancelled." if stopped_reason == "cancelled" else None,
        )


def create_audio_capture(
    config: Optional[AudioConfig] = None,
    vad: Optional[EnergyVAD] = None,
    device_manager: Optional[AudioDeviceManager] = None,
) -> AudioCaptureProtocol:
    """Create the appropriate audio capture adapter for the configured backend."""
    cfg = config or AudioConfig()
    if cfg.capture_backend == "fake":
        return FakeAudioCapture(vad=vad)
    if cfg.capture_backend == "sounddevice":
        return SoundDeviceAudioCapture(config=cfg, vad=vad)
    if cfg.capture_backend == "ffmpeg":
        return FFmpegAudioCapture(config=cfg, vad=vad, device_manager=device_manager)

    # Auto selection: prefer ffmpeg when installed (zero Python wheel issues on 3.15), else sounddevice.
    ff = FFmpegAudioCapture(config=cfg, vad=vad, device_manager=device_manager)
    if ff.is_available():
        return ff
    sd = SoundDeviceAudioCapture(config=cfg, vad=vad)
    if sd.is_available():
        return sd
    return ff
