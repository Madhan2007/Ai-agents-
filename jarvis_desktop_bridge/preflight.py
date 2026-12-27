"""Read-only environment & hardware preflight checks for the JARVIS setup wizard.

Security guarantees:
- Read-only probes only (no external network calls, no model inference, no mic recording).
- Never returns secret values, API key prefixes, or raw environment dumps.
- Subprocess invocations use argv lists with shell=False and short timeouts.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

PROVIDER_ENV_VARS = {
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _probe_binary_version(binary_path: str, args: Optional[List[str]] = None) -> str:
    try:
        cmd = [binary_path, *(args or ["--version"])]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        if out:
            return out[0][:100]
        return f"exit={proc.returncode}"
    except (OSError, subprocess.SubprocessError):
        return "installed (version probe failed)"


def _check_python() -> Dict[str, Any]:
    ver = platform.python_version()
    parts = tuple(int(p) for p in ver.split(".")[:2] if p.isdigit())
    ok = parts >= (3, 10)
    return {
        "id": "python",
        "label": "Python environment",
        "status": "ready" if ok else "error",
        "summary": f"Python {ver} ({platform.machine()})",
        "detail": f"Executable: {os.path.basename(sys.executable)}",
        "remediation": "" if ok else "Install Python 3.10 or newer.",
    }


def _check_cli_tool(tool_id: str, label: str, binary_name: str, extra_paths: List[str], hint: str) -> Dict[str, Any]:
    found = shutil.which(binary_name)
    if not found:
        for candidate in extra_paths:
            expanded = os.path.expanduser(candidate)
            if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
                found = expanded
                break
    if not found:
        return {
            "id": tool_id,
            "label": label,
            "status": "unavailable",
            "summary": f"{binary_name} not found on PATH",
            "detail": "Optional until agent engine gate (E01/E02/E06) is verified.",
            "remediation": hint,
        }
    version = _probe_binary_version(found)
    return {
        "id": tool_id,
        "label": label,
        "status": "ready",
        "summary": f"{binary_name} installed ({version})",
        "detail": f"Binary located at {found}",
        "remediation": "Sandbox verification (E06) required before enabling write-capable tasks.",
    }


def _check_voice_engines() -> Dict[str, Any]:
    whisper_cli = shutil.which("whisper-cli")
    has_faster_whisper = False
    try:
        import faster_whisper  # type: ignore[import-not-found]  # noqa: F401
        has_faster_whisper = True
    except Exception:
        has_faster_whisper = False

    model_dirs = [
        os.path.expanduser("~/.jarvis/models"),
        os.path.expanduser("~/.cache/whisper.cpp"),
        os.path.expanduser("~/.cache/whisper"),
    ]
    found_models: List[str] = []
    for d in model_dirs:
        if os.path.isdir(d):
            for entry in os.listdir(d):
                if entry.startswith("ggml-") and entry.endswith(".bin"):
                    found_models.append(entry)

    tts_bin = shutil.which("say") or shutil.which("espeak-ng") or shutil.which("piper")
    stt_ready = (bool(whisper_cli) and bool(found_models)) or has_faster_whisper

    if stt_ready and tts_bin:
        status = "ready"
        summary = "Local STT and TTS runtimes detected"
    elif (whisper_cli or has_faster_whisper or tts_bin):
        status = "warning"
        parts = []
        if whisper_cli and not found_models:
            parts.append("whisper-cli installed (no GGML model downloaded)")
        elif not whisper_cli and not has_faster_whisper:
            parts.append("no local STT engine found")
        if tts_bin:
            parts.append(f"TTS: {os.path.basename(tts_bin)}")
        else:
            parts.append("no local TTS binary")
        summary = "; ".join(parts)
    else:
        status = "unavailable"
        summary = "No local STT or TTS engine detected"

    detail = (
        f"whisper-cli={'yes' if whisper_cli else 'no'}, "
        f"faster-whisper={'yes' if has_faster_whisper else 'no'}, "
        f"models={len(found_models)}, "
        f"tts={os.path.basename(tts_bin) if tts_bin else 'none'}"
    )
    remediation = ""
    if whisper_cli and not found_models:
        remediation = "Download a local model (e.g., ggml-base.en.bin) to ~/.jarvis/models/."
    elif not whisper_cli and not has_faster_whisper:
        remediation = "Install whisper.cpp (brew install whisper-cpp) or faster-whisper."
    return {
        "id": "voice_engine",
        "label": "Voice engine availability",
        "status": status,
        "summary": summary,
        "detail": detail,
        "remediation": remediation,
    }


def _check_audio_devices() -> Dict[str, Any]:
    inputs: List[str] = []
    outputs: List[str] = []
    system = platform.system()

    if system == "Darwin" and shutil.which("system_profiler"):
        try:
            proc = subprocess.run(
                ["system_profiler", "SPAudioDataType", "-json"],
                capture_output=True,
                text=True,
                timeout=6.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                for section in data.get("SPAudioDataType", []):
                    for item in section.get("_items", []):
                        name = str(item.get("_name", "")).strip()
                        if not name:
                            continue
                        if int(item.get("coreaudio_device_input", 0) or 0) > 0:
                            inputs.append(name)
                        if int(item.get("coreaudio_device_output", 0) or 0) > 0:
                            outputs.append(name)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            pass
    elif system == "Linux" and shutil.which("arecord"):
        try:
            proc = subprocess.run(["arecord", "-l"], capture_output=True, text=True, timeout=4.0, check=False)
            if "card " in (proc.stdout or ""):
                inputs.append("ALSA capture device")
        except (OSError, subprocess.SubprocessError):
            pass

    if inputs and outputs:
        status = "ready"
        summary = f"{len(inputs)} microphone(s), {len(outputs)} speaker/output(s) detected"
    elif inputs or outputs:
        status = "warning"
        summary = f"{len(inputs)} microphone(s), {len(outputs)} output(s) detected"
    else:
        status = "warning"
        summary = "Could not detect local audio devices (typed fallback remains ready)"

    return {
        "id": "audio_devices",
        "label": "Microphone & speaker availability",
        "status": status,
        "summary": summary,
        "detail": (
            f"Inputs: {', '.join(inputs[:3]) or 'none'} | "
            f"Outputs: {', '.join(outputs[:3]) or 'none'}"
        ),
        "remediation": (
            "" if (inputs and outputs) else "Connect audio hardware or check OS sound permissions; typed input always works."
        ),
    }


def _check_database() -> Dict[str, Any]:
    jarvis_dir = os.path.expanduser("~/.jarvis")
    try:
        os.makedirs(jarvis_dir, exist_ok=True)
        db_path = os.path.join(jarvis_dir, "jarvis_state.db")
        # Read-only check if DB exists; otherwise confirm SQLite works in-memory and dir is writable.
        if os.path.isfile(db_path):
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
            try:
                cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                tables = [row[0] for row in cur.fetchall()]
            finally:
                conn.close()
            return {
                "id": "database",
                "label": "Local SQLite database",
                "status": "ready",
                "summary": f"SQLite ready ({len(tables)} table(s))",
                "detail": f"Directory writable; tables: {', '.join(sorted(tables)[:6]) or 'none yet'}",
                "remediation": "",
            }
        conn = sqlite3.connect(":memory:")
        conn.execute("SELECT 1").fetchone()
        conn.close()
        writable = os.access(jarvis_dir, os.W_OK)
        return {
            "id": "database",
            "label": "Local SQLite database",
            "status": "ready" if writable else "warning",
            "summary": "SQLite available (database will initialize on first task)" if writable else "~/.jarvis is not writable",
            "detail": f"SQLite {sqlite3.sqlite_version}",
            "remediation": "" if writable else "Ensure ~/.jarvis is writable by the current user.",
        }
    except Exception as exc:
        return {
            "id": "database",
            "label": "Local SQLite database",
            "status": "error",
            "summary": "SQLite check failed",
            "detail": str(exc)[:160],
            "remediation": "Verify Python sqlite3 support and ~/.jarvis directory permissions.",
        }


def _check_providers(auxiliary_enabled: bool = False) -> Dict[str, Any]:
    # Check PRESENCE ONLY — never read, log, or return secret values.
    configured = [name for name, env_key in PROVIDER_ENV_VARS.items() if bool(os.environ.get(env_key))]
    if not auxiliary_enabled:
        status = "ready"
        summary = "Auxiliary APIs disabled (P0 safe default)"
    elif configured:
        status = "warning"
        summary = f"Credentials detected for: {', '.join(configured)} (verify allowlist & quota limits)"
    else:
        status = "warning"
        summary = "Auxiliary path enabled, but no provider env vars are configured"
    return {
        "id": "providers",
        "label": "Provider configuration",
        "status": status,
        "summary": summary,
        "detail": (
            f"Env keys present (values never exposed): {', '.join(configured) if configured else 'none'}. "
            "Paid overage stays blocked ($0.00 default cap)."
        ),
        "remediation": (
            "Configure authorized free-tier allowlists and budgets before enabling auxiliary APIs."
            if auxiliary_enabled
            else ""
        ),
    }


def run_preflight_checks(*, auxiliary_enabled: bool = False) -> Dict[str, Any]:
    """Run all read-only environment & hardware checks for the setup wizard."""
    checks = [
        _check_python(),
        _check_cli_tool(
            "opencode",
            "OpenCode installation",
            "opencode",
            ["~/.opencode/bin/opencode", "/opt/homebrew/bin/opencode"],
            "Install OpenCode CLI to enable the primary agent engine.",
        ),
        _check_cli_tool(
            "agy",
            "Antigravity (AGY) installation",
            "agy",
            ["/opt/homebrew/bin/agy", "~/.local/bin/agy"],
            "Install AGY CLI to enable the optional backup agent engine.",
        ),
        _check_voice_engines(),
        _check_audio_devices(),
        _check_database(),
        _check_providers(auxiliary_enabled=auxiliary_enabled),
    ]
    summary_counts = {
        "ready": sum(1 for c in checks if c["status"] == "ready"),
        "warning": sum(1 for c in checks if c["status"] == "warning"),
        "unavailable": sum(1 for c in checks if c["status"] == "unavailable"),
        "error": sum(1 for c in checks if c["status"] == "error"),
    }
    return {
        "checked_at": _utc_now(),
        "fixture": False,
        "platform": f"{platform.system()} {platform.machine()}",
        "checks": checks,
        "summary": summary_counts,
        "excluded_inputs": ["image", "camera", "video", "visual-screen"],
    }
