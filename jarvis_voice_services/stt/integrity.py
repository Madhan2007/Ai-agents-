"""Local STT model integrity verification and runtime dependency checks.

Uses verified SHA-256 digests and exact byte sizes from the official
``ggerganov/whisper.cpp`` Hugging Face distribution (MIT license).
Never downloads automatically or contacts cloud speech APIs.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional

from .base import DEFAULT_MODEL_DIRS, find_local_whisper_model


@dataclass(frozen=True)
class OfficialModelSpec:
    model_id: str
    filename: str
    expected_bytes: int
    expected_sha256: str
    license: str
    source_url: str
    recommended_for_m1: bool = False


OFFICIAL_WHISPER_MODELS: Dict[str, OfficialModelSpec] = {
    "base": OfficialModelSpec(
        model_id="base",
        filename="ggml-base.bin",
        expected_bytes=147951465,
        expected_sha256="60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe",
        license="MIT (OpenAI Whisper weights / whisper.cpp GGML)",
        source_url="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin",
        recommended_for_m1=True,
    ),
    "tiny.en": OfficialModelSpec(
        model_id="tiny.en",
        filename="ggml-tiny.en.bin",
        expected_bytes=77704715,
        expected_sha256="921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f",
        license="MIT (OpenAI Whisper weights / whisper.cpp GGML)",
        source_url="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.en.bin",
        recommended_for_m1=False,
    ),
}


@dataclass(frozen=True)
class ModelIntegrityResult:
    model_id: str
    ok: bool
    status: str  # verified | missing | corrupt | size_mismatch | unverified_custom | unreadable
    path: Optional[str] = None
    size_bytes: Optional[int] = None
    expected_bytes: Optional[int] = None
    sha256: Optional[str] = None
    expected_sha256: Optional[str] = None
    error: Optional[str] = None
    remediation: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def compute_file_sha256(path: str, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def verify_model_integrity(
    model_id: str,
    *,
    explicit_path: Optional[str] = None,
    search_dirs: tuple[str, ...] = DEFAULT_MODEL_DIRS,
    compute_hash: bool = True,
) -> ModelIntegrityResult:
    """Verify presence, size, and SHA-256 checksum of a local whisper.cpp model."""
    spec = OFFICIAL_WHISPER_MODELS.get(model_id)
    found = find_local_whisper_model(model_id, explicit_path=explicit_path, search_dirs=search_dirs)
    remediation = (
        f"Run: bash jarvis_voice_services/scripts/setup_macos_voice.sh"
        if spec is None or model_id == "base"
        else f"Run: bash jarvis_voice_services/scripts/setup_macos_voice.sh --with-tiny-en"
    )

    if not found:
        return ModelIntegrityResult(
            model_id=model_id,
            ok=False,
            status="missing",
            expected_bytes=spec.expected_bytes if spec else None,
            expected_sha256=spec.expected_sha256 if spec else None,
            error=f"Local model file not found for '{model_id}'.",
            remediation=remediation,
        )

    try:
        actual_size = os.path.getsize(found)
    except OSError as exc:
        return ModelIntegrityResult(
            model_id=model_id,
            ok=False,
            status="unreadable",
            path=found,
            error=f"Could not read model file: {exc}",
            remediation=remediation,
        )

    if spec is None:
        return ModelIntegrityResult(
            model_id=model_id,
            ok=actual_size > 0,
            status="unverified_custom" if actual_size > 0 else "corrupt",
            path=found,
            size_bytes=actual_size,
            error=None if actual_size > 0 else "Model file is empty.",
            remediation=None if actual_size > 0 else remediation,
        )

    if actual_size != spec.expected_bytes:
        return ModelIntegrityResult(
            model_id=model_id,
            ok=False,
            status="size_mismatch",
            path=found,
            size_bytes=actual_size,
            expected_bytes=spec.expected_bytes,
            expected_sha256=spec.expected_sha256,
            error=f"Unexpected size for '{model_id}': got {actual_size} bytes, expected {spec.expected_bytes} bytes.",
            remediation=remediation,
        )

    if not compute_hash:
        return ModelIntegrityResult(
            model_id=model_id,
            ok=True,
            status="verified",
            path=found,
            size_bytes=actual_size,
            expected_bytes=spec.expected_bytes,
            expected_sha256=spec.expected_sha256,
        )

    actual_sha = compute_file_sha256(found)
    if actual_sha != spec.expected_sha256:
        return ModelIntegrityResult(
            model_id=model_id,
            ok=False,
            status="corrupt",
            path=found,
            size_bytes=actual_size,
            expected_bytes=spec.expected_bytes,
            sha256=actual_sha,
            expected_sha256=spec.expected_sha256,
            error=f"SHA-256 mismatch for '{model_id}' (file may be corrupted or tampered).",
            remediation=remediation,
        )

    return ModelIntegrityResult(
        model_id=model_id,
        ok=True,
        status="verified",
        path=found,
        size_bytes=actual_size,
        expected_bytes=spec.expected_bytes,
        sha256=actual_sha,
        expected_sha256=spec.expected_sha256,
    )


def check_all_models(
    *,
    search_dirs: tuple[str, ...] = DEFAULT_MODEL_DIRS,
    compute_hash: bool = True,
) -> List[ModelIntegrityResult]:
    return [
        verify_model_integrity(model_id, search_dirs=search_dirs, compute_hash=compute_hash)
        for model_id in OFFICIAL_WHISPER_MODELS
    ]


def check_runtime_dependencies() -> Dict[str, object]:
    """Return structured availability and remediation for local voice dependencies."""
    deps = {
        "whisper-cli": ("brew install whisper-cpp", shutil.which("whisper-cli")),
        "ffmpeg": ("brew install ffmpeg", shutil.which("ffmpeg")),
        "say": ("Built into macOS (no install needed)", shutil.which("say")),
        "afplay": ("Built into macOS (no install needed)", shutil.which("afplay")),
    }
    missing = [name for name, (_hint, path) in deps.items() if path is None]
    return {
        "ready": len(missing) == 0,
        "binaries": {name: {"available": path is not None, "path": path, "install_hint": hint} for name, (hint, path) in deps.items()},
        "missing": missing,
        "fallback": "Typed text input remains available even when voice binaries are missing.",
    }
