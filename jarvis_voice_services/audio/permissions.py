"""Operating-system microphone permission inspection.

Respects OS privacy boundaries: never attempts to bypass TCC or read
protected system databases. Reports permission state truthfully and gives
actionable remediation steps for the owner.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from typing import Optional

from ..contracts import PermissionState, PermissionStatus


def check_microphone_permission(
    *,
    probe_backend: bool = False,
    device_id: Optional[str] = None,
) -> PermissionStatus:
    """Check microphone permission status on the current operating system.

    When ``probe_backend`` is False (default, safe for diagnostics), inspects
    OS capability and tooling without opening the microphone stream.
    """
    system = platform.system()

    if system == "Darwin":
        remediation = (
            "Open System Settings -> Privacy & Security -> Microphone and enable "
            "access for your Terminal or JARVIS Desktop app."
        )
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            return PermissionStatus(
                permission="microphone",
                state=PermissionState.UNKNOWN,
                platform="macOS",
                can_prompt=True,
                detail="ffmpeg not found; cannot verify AVFoundation microphone capture access.",
                remediation=remediation,
            )

        if not probe_backend:
            return PermissionStatus(
                permission="microphone",
                state=PermissionState.UNDETERMINED,
                platform="macOS",
                can_prompt=True,
                detail=(
                    "macOS TCC microphone status cannot be read without opening the mic stream "
                    "or calling AVFoundation from the host app. Run a consented push-to-talk "
                    "smoke test to verify live access."
                ),
                remediation=remediation,
            )

        # Opt-in brief probe (0.2s) discarded in memory, never persisted.
        # Resolve the physical default AVFoundation device when device_id is unset
        # so virtual loopback devices (e.g. Microsoft Teams Audio at :0) do not hang.
        av_index = "0"
        if device_id and device_id.startswith("avfoundation:"):
            av_index = device_id.split(":", 1)[1]
        elif device_id is None:
            try:
                from .devices import AudioDeviceManager
                resolved, _ = AudioDeviceManager().resolve_input(None)
                if resolved and resolved.device_id.startswith("avfoundation:"):
                    av_index = resolved.device_id.split(":", 1)[1]
            except Exception:
                pass
        try:
            proc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "avfoundation",
                    "-i",
                    f":{av_index}",
                    "-t",
                    "0.1",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                timeout=4.0,
                check=False,
            )
            stderr = (proc.stderr or "").lower()
            if proc.returncode == 0:
                return PermissionStatus(
                    permission="microphone",
                    state=PermissionState.GRANTED,
                    platform="macOS",
                    can_prompt=False,
                    detail="Audio input probe succeeded (transient, discarded immediately).",
                )
            if "not authorized" in stderr or "permission" in stderr or "denied" in stderr:
                return PermissionStatus(
                    permission="microphone",
                    state=PermissionState.DENIED,
                    platform="macOS",
                    can_prompt=False,
                    detail="macOS denied microphone access for this process.",
                    remediation=remediation,
                )
            return PermissionStatus(
                permission="microphone",
                state=PermissionState.UNKNOWN,
                platform="macOS",
                can_prompt=True,
                detail=f"Audio probe returned exit code {proc.returncode}: {stderr[:160]}",
                remediation=remediation,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return PermissionStatus(
                permission="microphone",
                state=PermissionState.UNKNOWN,
                platform="macOS",
                can_prompt=True,
                detail=f"Microphone probe error: {exc}",
                remediation=remediation,
            )

    if system == "Linux":
        has_tools = bool(shutil.which("arecord") or shutil.which("parecord") or shutil.which("ffmpeg"))
        return PermissionStatus(
            permission="microphone",
            state=PermissionState.GRANTED if has_tools else PermissionState.UNKNOWN,
            platform="Linux",
            can_prompt=False,
            detail="Linux uses group/PipeWire/PulseAudio access control (audio group).",
            remediation="Ensure user is in the 'audio' group and PipeWire/PulseAudio is running.",
        )

    if system == "Windows":
        return PermissionStatus(
            permission="microphone",
            state=PermissionState.UNDETERMINED,
            platform="Windows",
            can_prompt=True,
            detail="Check Windows Settings -> Privacy & Security -> Microphone.",
            remediation="Enable 'Let desktop apps access your microphone' in Windows Settings.",
        )

    return PermissionStatus(
        permission="microphone",
        state=PermissionState.UNSUPPORTED,
        platform=system or "unknown",
        can_prompt=False,
        detail=f"Unsupported platform for microphone permission inspection: {system}",
    )


def get_first_launch_permission_guidance() -> dict:
    """Return clear first-launch microphone setup and privacy guidance for the UI."""
    system = platform.system()
    if system == "Darwin":
        steps = [
            "Open System Settings -> Privacy & Security -> Microphone.",
            "Enable access for your Terminal or JARVIS Desktop app.",
            "Select a physical microphone (avoid virtual loopback devices such as Teams Audio).",
            "Trigger push-to-talk once to confirm capture works; if denied, typed input remains active.",
        ]
    elif system == "Linux":
        steps = [
            "Ensure PipeWire or PulseAudio is running and your user is in the 'audio' group.",
            "Select your physical input device in Settings.",
        ]
    else:
        steps = [
            "Open OS Privacy Settings -> Microphone and enable access for JARVIS Desktop.",
            "If unavailable, continue using typed input.",
        ]
    return {
        "platform": system,
        "steps": steps,
        "privacy_guarantees": [
            "Push-to-talk only — no always-on listener by default.",
            "Raw microphone audio is kept transiently in memory/tempdir and deleted immediately.",
            "All speech recognition runs locally (whisper.cpp); zero paid or cloud speech APIs.",
            "Voice transcripts never authorize R2/R3 destructive actions without explicit UI approval.",
        ],
    }
