"""Cross-platform local audio device detection and selection.

Uses stdlib subprocess with argv lists (shell=False) only.
Never opens video/camera devices — filters strictly to audio input/output.
"""

from __future__ import annotations

import json
import logging
import platform
import re
import shutil
import subprocess
from typing import Dict, List, Optional, Sequence, Tuple

from ..contracts import AudioDevice

logger = logging.getLogger(__name__)

VIRTUAL_DEVICE_HINTS = ("virtual", "teams", "zoom", "blackhole", "loopback", "soundflower", "aggregate")


def _is_virtual_device(name: str, transport: str = "") -> bool:
    combined = f"{name} {transport}".lower()
    return any(hint in combined for hint in VIRTUAL_DEVICE_HINTS)


def _parse_avfoundation_audio_indices(ffmpeg_bin: str, timeout_sec: float = 5.0) -> Dict[str, str]:
    """Map macOS AVFoundation audio input device names to numeric indices."""
    mapping: Dict[str, str] = {}
    try:
        proc = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        # ffmpeg prints device lists to stderr and exits non-zero when input is empty.
        in_audio = False
        for line in (proc.stderr or "").splitlines():
            if "AVFoundation video devices:" in line:
                in_audio = False
                continue
            if "AVFoundation audio devices:" in line:
                in_audio = True
                continue
            if in_audio:
                match = re.search(r"\[(\d+)\]\s+(.+?)\s*$", line)
                if match:
                    mapping[match.group(2).strip()] = match.group(1)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Could not enumerate AVFoundation audio devices: %s", exc)
    return mapping


def _detect_macos_devices() -> List[AudioDevice]:
    """Detect macOS audio input/output devices via system_profiler JSON."""
    devices: List[AudioDevice] = []
    profiler = shutil.which("system_profiler")
    if not profiler:
        return devices

    ffmpeg_bin = shutil.which("ffmpeg")
    av_indices = _parse_avfoundation_audio_indices(ffmpeg_bin) if ffmpeg_bin else {}

    try:
        proc = subprocess.run(
            [profiler, "SPAudioDataType", "-json"],
            capture_output=True,
            text=True,
            timeout=8.0,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return devices
        data = json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        logger.warning("macOS audio detection failed: %s", exc)
        return devices

    for section in data.get("SPAudioDataType", []):
        for item in section.get("_items", []):
            name = str(item.get("_name", "")).strip()
            if not name:
                continue
            in_ch = int(item.get("coreaudio_device_input", 0) or 0)
            out_ch = int(item.get("coreaudio_device_output", 0) or 0)
            rate = int(item.get("coreaudio_device_srate", 48000) or 48000)
            transport = str(item.get("coreaudio_device_transport", "unknown"))
            is_default_in = item.get("coreaudio_default_audio_input_device") == "spaudio_yes"
            is_default_out = item.get("coreaudio_default_audio_output_device") == "spaudio_yes"
            is_virtual = _is_virtual_device(name, transport)

            if in_ch > 0:
                av_idx = av_indices.get(name)
                dev_id = f"avfoundation:{av_idx}" if av_idx is not None else f"coreaudio:in:{name}"
                devices.append(
                    AudioDevice(
                        device_id=dev_id,
                        name=name,
                        kind="input",
                        channels=in_ch,
                        sample_rate_hz=rate,
                        is_default=is_default_in,
                        is_virtual=is_virtual,
                        transport=transport,
                        backend="avfoundation" if av_idx is not None else "coreaudio",
                    )
                )
            if out_ch > 0:
                devices.append(
                    AudioDevice(
                        device_id=f"coreaudio:out:{name}",
                        name=name,
                        kind="output",
                        channels=out_ch,
                        sample_rate_hz=rate,
                        is_default=is_default_out,
                        is_virtual=is_virtual,
                        transport=transport,
                        backend="coreaudio",
                    )
                )
    return devices


def _detect_linux_devices() -> List[AudioDevice]:
    """Detect Linux audio devices via pactl or arecord/aplay when available."""
    devices: List[AudioDevice] = []
    arecord = shutil.which("arecord")
    if arecord:
        try:
            proc = subprocess.run([arecord, "-l"], capture_output=True, text=True, timeout=5.0, check=False)
            for line in (proc.stdout or "").splitlines():
                match = re.match(r"card\s+(\d+):\s+([^\[]+)\[([^\]]+)\],\s+device\s+(\d+):\s+([^\[]+)", line)
                if match:
                    card_idx, _cid, card_name, dev_idx, dev_name = match.groups()
                    name = f"{card_name.strip()} - {dev_name.strip()}"
                    devices.append(
                        AudioDevice(
                            device_id=f"alsa:hw:{card_idx},{dev_idx}",
                            name=name,
                            kind="input",
                            channels=1,
                            sample_rate_hz=48000,
                            is_default=(len(devices) == 0),
                            is_virtual=_is_virtual_device(name),
                            transport="alsa",
                            backend="alsa",
                        )
                    )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("arecord detection failed: %s", exc)
    return devices


def _detect_sounddevice_fallback() -> List[AudioDevice]:
    """Optional fallback using Python ``sounddevice`` when installed."""
    devices: List[AudioDevice] = []
    try:
        import sounddevice as sd  # type: ignore[import-not-found]
    except Exception:
        return devices

    try:
        default_pair = sd.default.device
        default_in = int(default_pair[0]) if default_pair and len(default_pair) >= 1 and default_pair[0] is not None else -1
        default_out = int(default_pair[1]) if default_pair and len(default_pair) >= 2 and default_pair[1] is not None else -1
        for idx, info in enumerate(sd.query_devices()):
            name = str(info.get("name", f"Device {idx}"))
            rate = int(info.get("default_samplerate", 48000) or 48000)
            in_ch = int(info.get("max_input_channels", 0) or 0)
            out_ch = int(info.get("max_output_channels", 0) or 0)
            if in_ch > 0:
                devices.append(
                    AudioDevice(
                        device_id=f"sounddevice:{idx}",
                        name=name,
                        kind="input",
                        channels=in_ch,
                        sample_rate_hz=rate,
                        is_default=(idx == default_in),
                        is_virtual=_is_virtual_device(name),
                        transport="portaudio",
                        backend="sounddevice",
                    )
                )
            if out_ch > 0:
                devices.append(
                    AudioDevice(
                        device_id=f"sounddevice:{idx}",
                        name=name,
                        kind="output",
                        channels=out_ch,
                        sample_rate_hz=rate,
                        is_default=(idx == default_out),
                        is_virtual=_is_virtual_device(name),
                        transport="portaudio",
                        backend="sounddevice",
                    )
                )
    except Exception as exc:
        logger.debug("sounddevice query failed: %s", exc)
    return devices


def detect_audio_devices() -> List[AudioDevice]:
    """Detect available local audio input and output devices for this OS."""
    system = platform.system()
    if system == "Darwin":
        devices = _detect_macos_devices()
    elif system == "Linux":
        devices = _detect_linux_devices()
    else:
        devices = []

    if not devices:
        devices = _detect_sounddevice_fallback()
    return devices


def select_device(
    devices: Sequence[AudioDevice],
    *,
    kind: str,
    requested_id: Optional[str] = None,
    prefer_physical: bool = True,
) -> Tuple[Optional[AudioDevice], Optional[str]]:
    """Select an audio device by ID, name, or default.

    Returns ``(device, error_message)``. If ``requested_id`` is explicitly
    specified and not found, returns ``(None, reason)`` rather than silently
    substituting a different device.
    """
    candidates = [d for d in devices if d.kind in (kind, "duplex")]
    if not candidates:
        return None, f"No {kind} audio devices detected"

    if requested_id:
        for dev in candidates:
            if dev.device_id == requested_id or dev.name.lower() == requested_id.lower():
                return dev, None
        return None, f"Requested {kind} device not found: {requested_id}"

    # Prefer OS default physical device, then any physical device (when prefer_physical=True),
    # then OS default virtual device, then first candidate.
    if prefer_physical:
        physical_defaults = [d for d in candidates if d.is_default and not d.is_virtual]
        if physical_defaults:
            return physical_defaults[0], None
        physical = [d for d in candidates if not d.is_virtual]
        if physical:
            return physical[0], None

    defaults = [d for d in candidates if d.is_default]
    if defaults:
        return defaults[0], None
    return candidates[0], None


class AudioDeviceManager:
    """Caches and manages detected local audio devices."""

    def __init__(self, device_provider=None) -> None:
        self._provider = device_provider or detect_audio_devices
        self._cached: Optional[List[AudioDevice]] = None

    def refresh(self) -> List[AudioDevice]:
        self._cached = list(self._provider())
        return list(self._cached)

    def list_devices(self, *, refresh: bool = False) -> List[AudioDevice]:
        if self._cached is None or refresh:
            return self.refresh()
        return list(self._cached)

    def list_inputs(self, *, refresh: bool = False) -> List[AudioDevice]:
        return [d for d in self.list_devices(refresh=refresh) if d.kind in ("input", "duplex")]

    def list_outputs(self, *, refresh: bool = False) -> List[AudioDevice]:
        return [d for d in self.list_devices(refresh=refresh) if d.kind in ("output", "duplex")]

    def resolve_input(self, device_id: Optional[str] = None) -> Tuple[Optional[AudioDevice], Optional[str]]:
        return select_device(self.list_inputs(), kind="input", requested_id=device_id)

    def resolve_output(self, device_id: Optional[str] = None) -> Tuple[Optional[AudioDevice], Optional[str]]:
        return select_device(self.list_outputs(), kind="output", requested_id=device_id)
