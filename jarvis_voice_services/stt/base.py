"""Shared STT model catalog, discovery, and factory helpers."""

from __future__ import annotations

import os
import shutil
from typing import List, Optional, Tuple

from ..config import STTConfig
from ..contracts import ModelSetupStatus, STTBackendType, STTModelInfo, STTProviderProtocol

DEFAULT_MODEL_DIRS: Tuple[str, ...] = (
    os.path.expanduser("~/.jarvis/models"),
    os.path.expanduser("~/.cache/whisper.cpp"),
    os.path.expanduser("~/.cache/whisper"),
    "/opt/homebrew/share/whisper.cpp",
)

STT_MODEL_CATALOG: Tuple[STTModelInfo, ...] = (
    STTModelInfo(
        model_id="tiny.en",
        backend=STTBackendType.WHISPER_CPP,
        family="whisper",
        size_label="tiny",
        estimated_ram_mb=273,
        estimated_disk_mb=75,
        languages=("en",),
        supports_tamil=False,
        license="MIT (OpenAI Whisper weights / whisper.cpp runtime)",
        source_url="https://huggingface.co/ggerganov/whisper.cpp",
        quantization="f16/q5_1",
    ),
    STTModelInfo(
        model_id="base.en",
        backend=STTBackendType.WHISPER_CPP,
        family="whisper",
        size_label="base",
        estimated_ram_mb=388,
        estimated_disk_mb=142,
        languages=("en",),
        supports_tamil=False,
        license="MIT (OpenAI Whisper weights / whisper.cpp runtime)",
        source_url="https://huggingface.co/ggerganov/whisper.cpp",
        quantization="f16/q5_1",
    ),
    STTModelInfo(
        model_id="base",
        backend=STTBackendType.WHISPER_CPP,
        family="whisper",
        size_label="base",
        estimated_ram_mb=388,
        estimated_disk_mb=142,
        languages=("en", "ta", "multilingual"),
        supports_tamil=True,
        license="MIT (OpenAI Whisper weights / whisper.cpp runtime)",
        source_url="https://huggingface.co/ggerganov/whisper.cpp",
        quantization="f16/q5_1",
    ),
    STTModelInfo(
        model_id="small",
        backend=STTBackendType.WHISPER_CPP,
        family="whisper",
        size_label="small",
        estimated_ram_mb=852,
        estimated_disk_mb=466,
        languages=("en", "ta", "multilingual"),
        supports_tamil=True,
        license="MIT (OpenAI Whisper weights / whisper.cpp runtime)",
        source_url="https://huggingface.co/ggerganov/whisper.cpp",
        quantization="f16/q5_1",
    ),
    STTModelInfo(
        model_id="base",
        backend=STTBackendType.FASTER_WHISPER,
        family="whisper-ct2",
        size_label="base",
        estimated_ram_mb=500,
        estimated_disk_mb=145,
        languages=("en", "ta", "multilingual"),
        supports_tamil=True,
        license="MIT (faster-whisper / Systran CTranslate2)",
        source_url="https://huggingface.co/Systran/faster-whisper-base",
        quantization="int8",
    ),
    STTModelInfo(
        model_id="small",
        backend=STTBackendType.FASTER_WHISPER,
        family="whisper-ct2",
        size_label="small",
        estimated_ram_mb=1050,
        estimated_disk_mb=480,
        languages=("en", "ta", "multilingual"),
        supports_tamil=True,
        license="MIT (faster-whisper / Systran CTranslate2)",
        source_url="https://huggingface.co/Systran/faster-whisper-small",
        quantization="int8",
    ),
)


def find_local_whisper_model(
    model_id: str,
    explicit_path: Optional[str] = None,
    search_dirs: Tuple[str, ...] = DEFAULT_MODEL_DIRS,
) -> Optional[str]:
    """Locate a downloaded whisper.cpp GGML model file on disk."""
    if explicit_path:
        expanded = os.path.expanduser(explicit_path)
        if os.path.isfile(expanded):
            return expanded
        return None

    candidate_names = [
        f"ggml-{model_id}.bin",
        f"ggml-{model_id}-q5_1.bin",
        f"ggml-{model_id}-q5_0.bin",
        f"ggml-{model_id}-q8_0.bin",
    ]
    if not model_id.endswith(".en"):
        candidate_names.extend([
            f"ggml-{model_id}.en.bin",
            f"ggml-{model_id}.en-q5_1.bin",
        ])

    for directory in search_dirs:
        if not os.path.isdir(directory):
            continue
        for fname in candidate_names:
            full = os.path.join(directory, fname)
            if os.path.isfile(full):
                return full
    return None


def get_model_setup_statuses(config: Optional[STTConfig] = None) -> List[ModelSetupStatus]:
    """Report installation/download readiness for supported local STT models."""
    cfg = config or STTConfig()
    statuses: List[ModelSetupStatus] = []
    has_fw = False
    try:
        import faster_whisper  # type: ignore[import-not-found]  # noqa: F401
        has_fw = True
    except Exception:
        has_fw = False

    has_wcpp = shutil.which("whisper-cli") is not None

    for info in STT_MODEL_CATALOG:
        if info.backend == STTBackendType.WHISPER_CPP:
            found = find_local_whisper_model(
                info.model_id,
                explicit_path=cfg.model_path if info.model_id == cfg.model_id else None,
            )
            size_mb = round(os.path.getsize(found) / (1024 * 1024), 2) if found else float(info.estimated_disk_mb)
            setup_cmd = (
                f"curl -L -o ~/.jarvis/models/ggml-{info.model_id}.bin "
                f"https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{info.model_id}.bin"
            )
            note = (
                "Ready (whisper-cli installed and model present)."
                if (has_wcpp and found)
                else (
                    "whisper-cli installed; model file not downloaded yet."
                    if has_wcpp
                    else "Install whisper.cpp (brew install whisper-cpp) and download GGML model."
                )
            )
            statuses.append(
                ModelSetupStatus(
                    backend=info.backend,
                    model_id=info.model_id,
                    installed=bool(found and has_wcpp),
                    local_path=found,
                    size_mb=size_mb,
                    download_required=(found is None),
                    setup_command=setup_cmd,
                    license=info.license,
                    languages=info.languages,
                    note=note,
                )
            )
        elif info.backend == STTBackendType.FASTER_WHISPER:
            statuses.append(
                ModelSetupStatus(
                    backend=info.backend,
                    model_id=info.model_id,
                    installed=has_fw,
                    local_path=None,
                    size_mb=float(info.estimated_disk_mb),
                    download_required=True,
                    setup_command="uv pip install faster-whisper  # Python 3.10-3.13 recommended for wheels",
                    license=info.license,
                    languages=info.languages,
                    note=(
                        "faster-whisper package installed (model downloads lazily on first load)."
                        if has_fw
                        else "Optional package not installed; prefer whisper.cpp on macOS Apple Silicon / Python 3.15."
                    ),
                )
            )
    return statuses


def create_stt_provider(config: Optional[STTConfig] = None) -> STTProviderProtocol:
    """Instantiate the configured local STT provider (never selects paid cloud)."""
    from .fake import FakeSTTProvider
    from .faster_whisper import FasterWhisperProvider
    from .whisper_cpp import WhisperCppProvider

    cfg = config or STTConfig()
    if cfg.backend == "fake":
        return FakeSTTProvider(model_id=cfg.model_id)
    if cfg.backend == "faster_whisper":
        return FasterWhisperProvider(cfg)
    if cfg.backend == "whisper_cpp":
        return WhisperCppProvider(cfg)

    # Auto mode: prefer whisper.cpp on Apple Silicon / when installed (native ARM64 + Metal, zero wheel issues).
    wcpp = WhisperCppProvider(cfg)
    if wcpp.is_available():
        return wcpp
    fw = FasterWhisperProvider(cfg)
    if fw.is_available():
        return fw
    return wcpp
