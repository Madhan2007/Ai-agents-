"""Local Text-to-Speech (TTS) adapters and interruptible speech queue."""

from .base import create_tts_provider
from .fake import FakeTTSProvider
from .generic_os import GenericOSTTSProvider
from .macos_say import MacOSSayTTSProvider
from .queue import SpeechQueueManager

__all__ = [
    "FakeTTSProvider",
    "GenericOSTTSProvider",
    "MacOSSayTTSProvider",
    "SpeechQueueManager",
    "create_tts_provider",
]
