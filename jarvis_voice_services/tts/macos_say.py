"""Native macOS TTS adapter backed by ``say`` and ``afplay``.

Features:
- Enumerates real installed macOS voices (including en_IN Aman/Rishi/Tara and ta_IN Vani).
- Configurable voice, speech rate (WPM), and volume (0.0..1.0).
- Interruptible playback with clean subprocess termination.
- Optional synthesis-to-WAV/AIFF inside a transient TemporaryDirectory for
  volume control and STT round-trip benchmarking (deleted immediately).
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, List, Optional, Tuple

from ..audio.playback import NativeAudioPlayback
from ..config import TTSConfig
from ..contracts import AudioPlaybackProtocol, TTSBackendType, TTSRequest, TTSResult, TTSVoiceInfo

logger = logging.getLogger(__name__)

VOICE_LINE_RE = re.compile(r"^(.+?)\s{2,}([a-z]{2}_[A-Z]{2})\s+#\s*(.*)$")


class MacOSSayTTSProvider:
    """Local OS-native TTS adapter using macOS ``say`` (shell=False)."""

    def __init__(
        self,
        config: Optional[TTSConfig] = None,
        playback: Optional[AudioPlaybackProtocol] = None,
    ) -> None:
        self.config = config or TTSConfig()
        self._playback: AudioPlaybackProtocol = playback or NativeAudioPlayback()
        self._say_bin: Optional[str] = shutil.which("say")
        self._lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[bytes]] = None
        self._stop_event = threading.Event()
        self._voices_cache: Optional[List[TTSVoiceInfo]] = None

    @property
    def backend_name(self) -> str:
        return "macos_say"

    def is_available(self) -> bool:
        if self._say_bin is None:
            self._say_bin = shutil.which("say")
        return self._say_bin is not None

    def list_voices(self, *, refresh: bool = False) -> List[TTSVoiceInfo]:
        if self._voices_cache is not None and not refresh:
            return list(self._voices_cache)
        if not self.is_available():
            return []
        assert self._say_bin is not None
        voices: List[TTSVoiceInfo] = []
        seen: set[Tuple[str, str]] = set()
        try:
            proc = subprocess.run(
                [self._say_bin, "-v", "?"],
                capture_output=True,
                text=True,
                timeout=6.0,
                check=False,
            )
            for line in (proc.stdout or "").splitlines():
                match = VOICE_LINE_RE.match(line.strip())
                if not match:
                    continue
                name, locale, sample = match.groups()
                key = (name.strip(), locale.strip())
                if key in seen:
                    continue
                seen.add(key)
                voices.append(
                    TTSVoiceInfo(
                        voice_id=name.strip(),
                        name=name.strip(),
                        locale=locale.strip(),
                        backend=TTSBackendType.MACOS_SAY,
                        sample_phrase=sample.strip(),
                        license="macOS system voice (local only; check Apple terms for redistribution)",
                        is_default=(name.strip() == self.config.voice_id),
                    )
                )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Failed to list macOS voices: %s", exc)
        self._voices_cache = voices
        return list(voices)

    def _resolve_voice(self, request: TTSRequest) -> Optional[str]:
        if request.voice_id:
            return request.voice_id
        if self.config.voice_id:
            return self.config.voice_id
        return None

    def synthesize_to_file(
        self,
        text: str,
        output_path: str,
        *,
        voice_id: Optional[str] = None,
        rate_wpm: Optional[int] = None,
        data_format: Optional[str] = None,
    ) -> Tuple[bool, float, Optional[str]]:
        """Synthesize text directly to a local audio file (used for playback & benchmarks)."""
        if not self.is_available():
            return False, 0.0, "macOS 'say' command not available."
        assert self._say_bin is not None

        cmd: List[str] = [self._say_bin, "-o", output_path]
        if data_format:
            cmd += [f"--data-format={data_format}"]
        if voice_id:
            cmd += ["-v", voice_id]
        rate = max(80, min(400, int(rate_wpm or self.config.rate_wpm)))
        cmd += ["-r", str(rate), "--", text]

        start = time.monotonic()
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                shell=False,
            )
            with self._lock:
                self._active_proc = proc
            while proc.poll() is None:
                if self._stop_event.is_set():
                    self._terminate(proc)
                    return False, (time.monotonic() - start) * 1000.0, "cancelled"
                time.sleep(0.02)
            elapsed_ms = (time.monotonic() - start) * 1000.0
            if proc.returncode != 0 or not os.path.isfile(output_path):
                stderr = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace").strip()
                return False, elapsed_ms, stderr or f"say exited with code {proc.returncode}"
            return True, elapsed_ms, None
        except OSError as exc:
            return False, (time.monotonic() - start) * 1000.0, str(exc)
        finally:
            with self._lock:
                self._active_proc = None

    def synthesize_and_speak(
        self,
        request: TTSRequest,
        *,
        cancel_event: Any = None,
    ) -> TTSResult:
        if not request.text.strip():
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                error_code="EMPTY_TEXT",
                error_message="Cannot synthesize empty text.",
            )
        if not self.is_available():
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                error_code="TTS_UNAVAILABLE",
                error_message="macOS 'say' binary not available.",
            )
        if self.config.muted:
            return TTSResult(
                success=True,
                request_id=request.request_id,
                backend=self.backend_name,
                voice_id=self._resolve_voice(request),
                chars_spoken=0,
            )

        self._stop_event.clear()
        if cancel_event is not None and cancel_event.is_set():
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                cancelled=True,
                error_code="CANCELLED",
                error_message="TTS cancelled before start.",
            )

        voice = self._resolve_voice(request)
        rate = max(80, min(400, int(request.rate_wpm or self.config.rate_wpm)))
        volume = max(0.0, min(1.0, float(request.volume)))
        start = time.monotonic()

        # When volume != 1.0 or playback override exists, synthesize to transient file and play via afplay.
        if volume < 0.999 or not isinstance(self._playback, NativeAudioPlayback):
            with tempfile.TemporaryDirectory(prefix="jarvis_tts_") as tmpdir:
                out_file = os.path.join(tmpdir, "speech.aiff")
                ok, synth_ms, err = self.synthesize_to_file(
                    request.text,
                    out_file,
                    voice_id=voice,
                    rate_wpm=rate,
                )
                if not ok:
                    cancelled = err == "cancelled" or (cancel_event is not None and cancel_event.is_set())
                    return TTSResult(
                        success=False,
                        request_id=request.request_id,
                        backend=self.backend_name,
                        voice_id=voice,
                        cancelled=cancelled,
                        latency_ms=round(synth_ms, 2),
                        error_code="CANCELLED" if cancelled else "SYNTH_FAILED",
                        error_message=err,
                    )
                first_audio_ms = round(synth_ms, 2)
                play_ok, play_err = self._playback.play_file(
                    out_file,
                    device_id=request.output_device_id,
                    volume=volume,
                    stop_event=cancel_event or self._stop_event,
                )
                total_ms = round((time.monotonic() - start) * 1000.0, 2)
                cancelled = play_err == "cancelled"
                return TTSResult(
                    success=play_ok,
                    request_id=request.request_id,
                    backend=self.backend_name,
                    voice_id=voice,
                    cancelled=cancelled,
                    latency_ms=total_ms,
                    first_audio_ms=first_audio_ms,
                    chars_spoken=len(request.text) if play_ok else 0,
                    error_code="CANCELLED" if cancelled else (None if play_ok else "PLAYBACK_FAILED"),
                    error_message=play_err,
                )

        # Direct low-latency macOS say playback
        assert self._say_bin is not None
        cmd: List[str] = [self._say_bin]
        if voice:
            cmd += ["-v", voice]
        cmd += ["-r", str(rate), "--", request.text]

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                shell=False,
            )
        except OSError as exc:
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                voice_id=voice,
                error_code="SPAWN_ERROR",
                error_message=str(exc),
            )

        with self._lock:
            self._active_proc = proc

        try:
            while proc.poll() is None:
                if self._stop_event.is_set() or (cancel_event is not None and cancel_event.is_set()):
                    self._terminate(proc)
                    return TTSResult(
                        success=False,
                        request_id=request.request_id,
                        backend=self.backend_name,
                        voice_id=voice,
                        cancelled=True,
                        latency_ms=round((time.monotonic() - start) * 1000.0, 2),
                        error_code="CANCELLED",
                        error_message="Speech interrupted.",
                    )
                time.sleep(0.02)

            total_ms = round((time.monotonic() - start) * 1000.0, 2)
            if proc.returncode != 0:
                stderr = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace").strip()
                return TTSResult(
                    success=False,
                    request_id=request.request_id,
                    backend=self.backend_name,
                    voice_id=voice,
                    latency_ms=total_ms,
                    error_code="TTS_ERROR",
                    error_message=stderr[:300] or f"say exited with code {proc.returncode}",
                )
            return TTSResult(
                success=True,
                request_id=request.request_id,
                backend=self.backend_name,
                voice_id=voice,
                latency_ms=total_ms,
                chars_spoken=len(request.text),
            )
        finally:
            with self._lock:
                self._active_proc = None

    def stop(self) -> None:
        self._stop_event.set()
        self._playback.stop()
        with self._lock:
            proc = self._active_proc
            if proc is not None and proc.poll() is None:
                self._terminate(proc)

    @staticmethod
    def _terminate(proc: subprocess.Popen[bytes]) -> None:
        try:
            proc.terminate()
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.wait(timeout=0.5)
            except OSError:
                pass
        except OSError:
            pass
