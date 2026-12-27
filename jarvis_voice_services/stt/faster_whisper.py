"""Optional Faster-Whisper (CTranslate2) local STT adapter.

Degrades gracefully when ``faster-whisper`` is not installed (for example on
Python 3.15 before upstream binary wheels are published).
"""

from __future__ import annotations

import logging
import math
import os
import tempfile
import time
from typing import Any, List, Optional, Tuple

from ..audio.vad import pcm_to_wav_bytes
from ..config import STTConfig
from ..contracts import AudioFormat, TranscriptResult, TranscriptSegment

logger = logging.getLogger(__name__)


class FasterWhisperProvider:
    """CPU-friendly int8 local STT adapter backed by ``faster-whisper``."""

    def __init__(self, config: Optional[STTConfig] = None) -> None:
        self.config = config or STTConfig()
        self._model: Any = None
        self._loaded: bool = False

    @property
    def backend_name(self) -> str:
        return "faster_whisper"

    @property
    def model_id(self) -> str:
        return self.config.model_id

    @property
    def is_loaded(self) -> bool:
        return self._loaded and self._model is not None

    def is_available(self) -> bool:
        try:
            import faster_whisper  # type: ignore[import-not-found]  # noqa: F401
            return True
        except Exception:
            return False

    def load(self) -> Tuple[bool, Optional[str]]:
        if self._loaded and self._model is not None:
            return True, None
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-not-found]
        except Exception:
            return (
                False,
                "Optional package 'faster-whisper' is not installed. "
                "Use whisper_cpp on macOS/Python 3.15 or install faster-whisper in Python 3.10-3.13.",
            )

        try:
            model_target = self.config.model_path or self.config.model_id
            self._model = WhisperModel(
                model_target,
                device="cpu",
                compute_type=self.config.compute_type,
                cpu_threads=self.config.cpu_threads,
            )
            self._loaded = True
            logger.info("faster-whisper model loaded: %s (%s)", model_target, self.config.compute_type)
            return True, None
        except Exception as exc:
            self._model = None
            self._loaded = False
            return False, f"Failed to load faster-whisper model '{self.config.model_id}': {exc}"

    def unload(self) -> None:
        self._model = None
        self._loaded = False

    def transcribe(
        self,
        pcm_bytes: bytes,
        *,
        audio_format: AudioFormat,
        language: Optional[str] = None,
        cancel_event: Any = None,
    ) -> TranscriptResult:
        audio_duration_ms = (
            (len(pcm_bytes) / audio_format.bytes_per_second) * 1000.0
            if audio_format.bytes_per_second
            else 0.0
        )
        if not pcm_bytes:
            return TranscriptResult(
                success=False,
                backend=self.backend_name,
                model_id=self.model_id,
                error_code="EMPTY_AUDIO",
                error_message="No audio samples provided.",
            )

        if not self._loaded:
            ok, err = self.load()
            if not ok:
                return TranscriptResult(
                    success=False,
                    backend=self.backend_name,
                    model_id=self.model_id,
                    audio_duration_ms=audio_duration_ms,
                    error_code="MODEL_LOAD_FAILED",
                    error_message=err or "Could not load faster-whisper model.",
                )

        if cancel_event is not None and cancel_event.is_set():
            return TranscriptResult(
                success=False,
                backend=self.backend_name,
                model_id=self.model_id,
                audio_duration_ms=audio_duration_ms,
                error_code="CANCELLED",
                error_message="Transcription cancelled.",
            )

        wav_bytes = pcm_to_wav_bytes(pcm_bytes, audio_format)
        start = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="jarvis_fw_") as tmpdir:
            wav_path = os.path.join(tmpdir, "input.wav")
            with open(wav_path, "wb") as fh:
                fh.write(wav_bytes)
            try:
                lang_arg = None if (language or self.config.language) == "auto" else (language or self.config.language)
                seg_iter, info = self._model.transcribe(
                    wav_path,
                    language=lang_arg,
                    beam_size=self.config.beam_size,
                    vad_filter=True,
                )
                segments: List[TranscriptSegment] = []
                texts: List[str] = []
                confs: List[float] = []
                for seg in seg_iter:
                    if cancel_event is not None and cancel_event.is_set():
                        return TranscriptResult(
                            success=False,
                            backend=self.backend_name,
                            model_id=self.model_id,
                            latency_ms=(time.monotonic() - start) * 1000.0,
                            audio_duration_ms=audio_duration_ms,
                            error_code="CANCELLED",
                            error_message="Transcription cancelled during decoding.",
                        )
                    txt = str(seg.text).strip()
                    if txt:
                        texts.append(txt)
                    avg_lp = getattr(seg, "avg_logprob", None)
                    conf = round(max(0.0, min(1.0, math.exp(avg_lp))), 4) if isinstance(avg_lp, (int, float)) else None
                    if conf is not None:
                        confs.append(conf)
                    segments.append(
                        TranscriptSegment(
                            start_ms=int(seg.start * 1000),
                            end_ms=int(seg.end * 1000),
                            text=txt,
                            confidence=conf,
                            no_speech_prob=getattr(seg, "no_speech_prob", None),
                        )
                    )
                latency_ms = (time.monotonic() - start) * 1000.0
                overall_conf = round(sum(confs) / len(confs), 4) if confs else None
                needs_review = overall_conf is not None and overall_conf < self.config.confidence_review_threshold
                return TranscriptResult(
                    success=True,
                    text=" ".join(texts).strip(),
                    language=getattr(info, "language", lang_arg),
                    language_confidence=getattr(info, "language_probability", None),
                    confidence=overall_conf,
                    segments=tuple(segments),
                    backend=self.backend_name,
                    model_id=self.model_id,
                    latency_ms=round(latency_ms, 2),
                    audio_duration_ms=round(audio_duration_ms, 2),
                    rtf=round(latency_ms / audio_duration_ms, 3) if audio_duration_ms > 0 else None,
                    needs_review=needs_review,
                    review_reason="Low confidence" if needs_review else None,
                )
            except Exception as exc:
                return TranscriptResult(
                    success=False,
                    backend=self.backend_name,
                    model_id=self.model_id,
                    latency_ms=(time.monotonic() - start) * 1000.0,
                    audio_duration_ms=audio_duration_ms,
                    error_code="TRANSCRIPTION_FAILED",
                    error_message=str(exc),
                )
