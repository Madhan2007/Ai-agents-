"""Cross-platform local TTS fallback (espeak-ng / piper) with safe subprocess control."""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
from typing import Any, List, Optional

from ..config import TTSConfig
from ..contracts import TTSBackendType, TTSRequest, TTSResult, TTSVoiceInfo


class GenericOSTTSProvider:
    """Supports local ``espeak-ng`` on Linux/other platforms cleanly."""

    def __init__(self, config: Optional[TTSConfig] = None) -> None:
        self.config = config or TTSConfig()
        self._lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[bytes]] = None
        self._stop_event = threading.Event()

    @property
    def backend_name(self) -> str:
        if self.config.backend == "piper" and shutil.which("piper"):
            return "piper"
        return "espeak_ng"

    def _binary(self) -> Optional[str]:
        if self.config.backend == "piper":
            return shutil.which("piper")
        return shutil.which("espeak-ng") or shutil.which("espeak")

    def is_available(self) -> bool:
        return self._binary() is not None

    def list_voices(self) -> List[TTSVoiceInfo]:
        binary = self._binary()
        if not binary or "espeak" not in binary:
            return []
        try:
            proc = subprocess.run([binary, "--voices"], capture_output=True, text=True, timeout=5.0, check=False)
            voices: List[TTSVoiceInfo] = []
            for line in (proc.stdout or "").splitlines()[1:]:
                parts = line.split()
                if len(parts) >= 4:
                    voices.append(
                        TTSVoiceInfo(
                            voice_id=parts[3],
                            name=parts[3],
                            locale=parts[1],
                            backend=TTSBackendType.ESPEAK_NG,
                            license="GPL-3.0 (espeak-ng)",
                        )
                    )
            return voices
        except (OSError, subprocess.SubprocessError):
            return []

    def synthesize_and_speak(
        self,
        request: TTSRequest,
        *,
        cancel_event: Any = None,
    ) -> TTSResult:
        binary = self._binary()
        if not binary:
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                error_code="TTS_UNAVAILABLE",
                error_message="No local espeak-ng/piper binary installed.",
            )
        if not request.text.strip():
            return TTSResult(
                success=False,
                request_id=request.request_id,
                backend=self.backend_name,
                error_code="EMPTY_TEXT",
                error_message="Cannot synthesize empty text.",
            )
        if self.config.muted:
            return TTSResult(
                success=True,
                request_id=request.request_id,
                backend=self.backend_name,
                chars_spoken=0,
            )

        self._stop_event.clear()
        rate = max(80, min(400, int(request.rate_wpm or self.config.rate_wpm)))
        amp = int(max(0.0, min(1.0, float(request.volume))) * 200)
        cmd = [binary, "-s", str(rate), "-a", str(amp)]
        if request.voice_id:
            cmd += ["-v", request.voice_id]
        cmd.append(request.text)

        start = time.monotonic()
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
                error_code="SPAWN_ERROR",
                error_message=str(exc),
            )

        with self._lock:
            self._active_proc = proc

        try:
            while proc.poll() is None:
                if self._stop_event.is_set() or (cancel_event is not None and cancel_event.is_set()):
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    return TTSResult(
                        success=False,
                        request_id=request.request_id,
                        backend=self.backend_name,
                        cancelled=True,
                        latency_ms=round((time.monotonic() - start) * 1000.0, 2),
                        error_code="CANCELLED",
                        error_message="Speech cancelled.",
                    )
                time.sleep(0.02)
            total_ms = round((time.monotonic() - start) * 1000.0, 2)
            ok = proc.returncode == 0
            return TTSResult(
                success=ok,
                request_id=request.request_id,
                backend=self.backend_name,
                voice_id=request.voice_id,
                latency_ms=total_ms,
                chars_spoken=len(request.text) if ok else 0,
                error_code=None if ok else "TTS_ERROR",
            )
        finally:
            with self._lock:
                self._active_proc = None

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            proc = self._active_proc
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
