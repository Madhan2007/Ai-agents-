"""Local Speech-to-Text (STT) adapters and evaluation helpers."""

from .base import STT_MODEL_CATALOG, create_stt_provider, find_local_whisper_model, get_model_setup_statuses
from .evaluator import compute_cer, compute_wer, evaluate_stt_options, evaluate_tamil_tanglish_readiness
from .fake import FakeSTTProvider
from .faster_whisper import FasterWhisperProvider
from .whisper_cpp import WhisperCppProvider

__all__ = [
    "STT_MODEL_CATALOG",
    "FakeSTTProvider",
    "FasterWhisperProvider",
    "WhisperCppProvider",
    "compute_cer",
    "compute_wer",
    "create_stt_provider",
    "evaluate_stt_options",
    "evaluate_tamil_tanglish_readiness",
    "find_local_whisper_model",
    "get_model_setup_statuses",
]
