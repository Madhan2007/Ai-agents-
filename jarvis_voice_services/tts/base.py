"""TTS provider factory (strictly local, zero paid cloud fallback)."""

from __future__ import annotations

import platform
from typing import Optional

from ..config import TTSConfig
from ..contracts import TTSProviderProtocol


def create_tts_provider(config: Optional[TTSConfig] = None) -> TTSProviderProtocol:
    from .fake import FakeTTSProvider
    from .generic_os import GenericOSTTSProvider
    from .macos_say import MacOSSayTTSProvider

    cfg = config or TTSConfig()
    if cfg.backend == "fake":
        return FakeTTSProvider()
    if cfg.backend == "macos_say":
        return MacOSSayTTSProvider(cfg)
    if cfg.backend in {"piper", "espeak_ng"}:
        return GenericOSTTSProvider(cfg)

    # Auto selection by OS
    if platform.system() == "Darwin":
        mac = MacOSSayTTSProvider(cfg)
        if mac.is_available():
            return mac
    return GenericOSTTSProvider(cfg)
