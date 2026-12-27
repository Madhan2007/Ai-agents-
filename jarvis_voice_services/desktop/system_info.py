"""Operating-system and hardware detection with compatibility evaluation."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from typing import Dict, List, Optional

from ..contracts import CompatibilityCheck, HardwareProfile, ServiceStatus

RELEVANT_BINARIES = (
    "whisper-cli",
    "ffmpeg",
    "say",
    "afplay",
    "osascript",
    "arecord",
    "paplay",
    "espeak-ng",
    "piper",
    "notify-send",
    "opencode",
    "uv",
)


def _run_text(cmd: List[str], timeout: float = 3.0) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if proc.returncode == 0:
            return (proc.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def _detect_cpu_and_ram(system: str) -> tuple[str, int, Optional[int], str]:
    cpu_model = platform.processor() or platform.machine() or "unknown"
    ram_total_mb = 0
    ram_avail_mb: Optional[int] = None
    gpu_summary = "unknown"

    if system == "Darwin":
        brand = _run_text(["sysctl", "-n", "machdep.cpu.brand_string"])
        if brand:
            cpu_model = brand
        mem_bytes = _run_text(["sysctl", "-n", "hw.memsize"])
        if mem_bytes.isdigit():
            ram_total_mb = int(mem_bytes) // (1024 * 1024)
        vm_out = _run_text(["vm_stat"])
        if vm_out:
            page_size = 16384 if platform.machine() == "arm64" else 4096
            free_pages = 0
            for line in vm_out.splitlines():
                if any(k in line for k in ("Pages free:", "Pages inactive:", "Pages speculative:")):
                    digits = "".join(ch for ch in line if ch.isdigit())
                    if digits:
                        free_pages += int(digits)
            if free_pages > 0:
                ram_avail_mb = (free_pages * page_size) // (1024 * 1024)
        if platform.machine() == "arm64":
            gpu_summary = "Apple Silicon unified GPU (Metal supported)"
        else:
            gpu_summary = "Intel/macOS graphics"

    elif system == "Linux":
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.lower().startswith("model name"):
                        cpu_model = line.split(":", 1)[1].strip()
                        break
        except OSError:
            pass
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        ram_total_mb = kb // 1024
                    elif line.startswith("MemAvailable:"):
                        kb = int(line.split()[1])
                        ram_avail_mb = kb // 1024
        except OSError:
            pass
        gpu_summary = "CPU default (GPU probe skipped)"

    return cpu_model, ram_total_mb, ram_avail_mb, gpu_summary


def detect_hardware_profile() -> HardwareProfile:
    """Inspect host OS, CPU, RAM, Python version, and relevant local binaries."""
    system = platform.system()
    arch = platform.machine()
    os_version = platform.platform()
    if system == "Darwin":
        ver = _run_text(["sw_vers", "-productVersion"])
        build = _run_text(["sw_vers", "-buildVersion"])
        if ver:
            os_version = f"macOS {ver}" + (f" ({build})" if build else "")

    cpu_model, ram_total_mb, ram_avail_mb, gpu_summary = _detect_cpu_and_ram(system)
    binaries: Dict[str, Optional[str]] = {name: shutil.which(name) for name in RELEVANT_BINARIES}

    return HardwareProfile(
        os_name=system,
        os_version=os_version,
        machine_arch=arch,
        cpu_model=cpu_model,
        cpu_cores=os.cpu_count() or 1,
        ram_total_mb=ram_total_mb,
        ram_available_mb=ram_avail_mb,
        python_version=platform.python_version(),
        is_apple_silicon=(system == "Darwin" and arch == "arm64"),
        gpu_summary=gpu_summary,
        available_binaries=binaries,
    )


def evaluate_hardware_compatibility(profile: HardwareProfile) -> List[CompatibilityCheck]:
    """Evaluate local voice & desktop readiness against detected hardware."""
    checks: List[CompatibilityCheck] = []

    # RAM check
    if profile.ram_total_mb >= 16384:
        checks.append(
            CompatibilityCheck(
                component="memory",
                compatible=True,
                status=ServiceStatus.HEALTHY,
                summary=f"{profile.ram_total_mb} MB RAM detected — supports Whisper small/medium comfortably.",
            )
        )
    elif profile.ram_total_mb >= 8192:
        checks.append(
            CompatibilityCheck(
                component="memory",
                compatible=True,
                status=ServiceStatus.HEALTHY,
                summary=f"{profile.ram_total_mb} MB RAM detected — suitable for Whisper tiny/base (small with caution).",
                recommendation="Prefer 'base.en' or 'base' (q5_1/int8) to leave headroom for desktop apps and core.",
            )
        )
    elif profile.ram_total_mb > 0:
        checks.append(
            CompatibilityCheck(
                component="memory",
                compatible=True,
                status=ServiceStatus.DEGRADED,
                summary=f"Low RAM ({profile.ram_total_mb} MB) — restrict STT to 'tiny' model.",
                recommendation="Use tiny.en / tiny and unload model between turns.",
            )
        )
    else:
        checks.append(
            CompatibilityCheck(
                component="memory",
                compatible=False,
                status=ServiceStatus.UNKNOWN,
                summary="Total host RAM could not be determined.",
            )
        )

    # Audio capture tooling check
    has_ffmpeg = bool(profile.available_binaries.get("ffmpeg"))
    has_arecord = bool(profile.available_binaries.get("arecord"))
    if has_ffmpeg or has_arecord:
        tool = "ffmpeg" if has_ffmpeg else "arecord"
        checks.append(
            CompatibilityCheck(
                component="audio_capture",
                compatible=True,
                status=ServiceStatus.HEALTHY,
                summary=f"Local audio capture tool available ({tool}).",
            )
        )
    else:
        checks.append(
            CompatibilityCheck(
                component="audio_capture",
                compatible=False,
                status=ServiceStatus.UNAVAILABLE,
                summary="No local audio capture binary found (ffmpeg/arecord).",
                recommendation="Install ffmpeg (e.g., brew install ffmpeg) or sounddevice.",
            )
        )

    # STT runtime check
    has_wcpp = bool(profile.available_binaries.get("whisper-cli"))
    has_fw = False
    try:
        import faster_whisper  # type: ignore[import-not-found]  # noqa: F401
        has_fw = True
    except Exception:
        has_fw = False

    if has_wcpp:
        checks.append(
            CompatibilityCheck(
                component="stt_runtime",
                compatible=True,
                status=ServiceStatus.HEALTHY,
                summary="whisper.cpp (whisper-cli) installed locally.",
                recommendation=(
                    "Ensure a GGML model (e.g. ggml-base.en.bin) is present in ~/.jarvis/models/."
                ),
            )
        )
    elif has_fw:
        checks.append(
            CompatibilityCheck(
                component="stt_runtime",
                compatible=True,
                status=ServiceStatus.HEALTHY,
                summary="faster-whisper Python package installed locally.",
            )
        )
    else:
        checks.append(
            CompatibilityCheck(
                component="stt_runtime",
                compatible=False,
                status=ServiceStatus.UNAVAILABLE,
                summary="No local STT runtime found (whisper-cli or faster-whisper).",
                recommendation="Run: brew install whisper-cpp",
            )
        )

    # TTS runtime check
    has_tts = any(
        profile.available_binaries.get(b) for b in ("say", "espeak-ng", "piper")
    )
    checks.append(
        CompatibilityCheck(
            component="tts_runtime",
            compatible=has_tts,
            status=ServiceStatus.HEALTHY if has_tts else ServiceStatus.UNAVAILABLE,
            summary="Local OS TTS binary available." if has_tts else "No local TTS binary found.",
            recommendation="" if has_tts else "Install espeak-ng or piper on non-macOS systems.",
        )
    )

    # Python wheel advisory for faster-whisper
    py_parts = tuple(int(p) for p in profile.python_version.split(".")[:2] if p.isdigit())
    if len(py_parts) == 2 and py_parts >= (3, 14) and not has_fw:
        checks.append(
            CompatibilityCheck(
                component="python_compatibility",
                compatible=True,
                status=ServiceStatus.DEGRADED,
                summary=f"Python {profile.python_version} is newer than typical CTranslate2/faster-whisper wheel targets.",
                recommendation="Use native whisper.cpp (whisper-cli) or run faster-whisper inside a Python 3.12 uv venv.",
            )
        )

    return checks
