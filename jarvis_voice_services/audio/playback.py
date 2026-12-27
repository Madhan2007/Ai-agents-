"""Interruptible local audio file playback adapters."""

from __future__ import annotations

import logging
import platform
import shutil
import subprocess
import threading
from typing import List, Optional, Tuple

from ..contracts import AudioPlaybackProtocol

logger = logging.getLogger(__name__)


class NativeAudioPlayback:
    """Plays local audio files using OS-native players (afplay/paplay/aplay)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[bytes]] = None
        self._stop_event = threading.Event()

    def is_available(self) -> bool:
        return self._find_player() is not None

    @staticmethod
    def _find_player() -> Optional[str]:
        system = platform.system()
        if system == "Darwin":
            return shutil.which("afplay")
        if system == "Linux":
            return shutil.which("paplay") or shutil.which("aplay") or shutil.which("ffplay")
        return shutil.which("ffplay")

    def _build_cmd(self, player: str, file_path: str, volume: float) -> List[str]:
        base = player.rsplit("/", 1)[-1]
        vol = max(0.0, min(1.0, volume))
        if base == "afplay":
            return [player, "-v", f"{vol:.2f}", file_path]
        if base == "paplay":
            pa_vol = int(vol * 65536)
            return [player, f"--volume={pa_vol}", file_path]
        if base == "ffplay":
            return [player, "-nodisp", "-autoexit", "-loglevel", "error", "-volume", str(int(vol * 100)), file_path]
        return [player, file_path]

    def play_file(
        self,
        file_path: str,
        *,
        device_id: Optional[str] = None,  # noqa: ARG002 - native afplay uses system default
        volume: float = 1.0,
        stop_event: Optional[threading.Event] = None,
    ) -> Tuple[bool, Optional[str]]:
        player = self._find_player()
        if not player:
            return False, "No native audio player binary found (afplay/paplay/aplay)."

        self._stop_event.clear()
        cmd = self._build_cmd(player, file_path, volume)
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                shell=False,
            )
        except OSError as exc:
            return False, str(exc)

        with self._lock:
            self._active_proc = proc

        try:
            while proc.poll() is None:
                if self._stop_event.is_set() or (stop_event is not None and stop_event.is_set()):
                    self._terminate(proc)
                    return False, "cancelled"
                threading.Event().wait(0.03)
            if proc.returncode != 0:
                stderr = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace").strip()
                return False, stderr or f"Player exited with code {proc.returncode}"
            return True, None
        finally:
            with self._lock:
                self._active_proc = None

    def stop(self) -> None:
        self._stop_event.set()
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


class FakeAudioPlayback:
    """Deterministic fake audio playback for offline tests."""

    def __init__(self, *, play_delay_sec: float = 0.0, should_fail: bool = False) -> None:
        self.play_delay_sec = play_delay_sec
        self.should_fail = should_fail
        self.played_files: List[str] = []
        self.stopped_count = 0
        self._stop_event = threading.Event()

    def play_file(
        self,
        file_path: str,
        *,
        device_id: Optional[str] = None,
        volume: float = 1.0,  # noqa: ARG002
        stop_event: Optional[threading.Event] = None,
    ) -> Tuple[bool, Optional[str]]:
        self._stop_event.clear()
        if self.should_fail:
            return False, "Simulated playback error"
        if self.play_delay_sec > 0:
            deadline = threading.Event()
            if self._stop_event.wait(self.play_delay_sec) or (stop_event is not None and stop_event.is_set()):
                return False, "cancelled"
            del deadline
        elif self._stop_event.is_set() or (stop_event is not None and stop_event.is_set()):
            return False, "cancelled"
        self.played_files.append(file_path)
        return True, None

    def stop(self) -> None:
        self.stopped_count += 1
        self._stop_event.set()


def create_audio_playback() -> AudioPlaybackProtocol:
    return NativeAudioPlayback()
