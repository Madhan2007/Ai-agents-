"""Local whisper.cpp (``whisper-cli``) Speech-to-Text adapter.

Why whisper.cpp is the preferred default on Apple M1 / 8 GB RAM / Python 3.15:
- Pre-installed native ARM64 binary with Apple Metal acceleration.
- Zero Python C-extension/wheel dependency issues (works on Python 3.10-3.15).
- Low memory footprint (~273 MB tiny, ~388 MB base, ~852 MB small).
- Strictly local execution; transient WAV files live inside a TemporaryDirectory
  and are deleted immediately on completion, cancellation, or error (NFR-02).
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, List, Optional, Tuple

from ..audio.vad import pcm_to_wav_bytes
from ..config import STTConfig
from ..contracts import AudioFormat, TranscriptResult, TranscriptSegment
from .base import find_local_whisper_model
from .integrity import verify_model_integrity

logger = logging.getLogger(__name__)


class WhisperCppProvider:
    """Adapter invoking the local ``whisper-cli`` binary safely (shell=False)."""

    def __init__(self, config: Optional[STTConfig] = None) -> None:
        self.config = config or STTConfig()
        self._binary: Optional[str] = shutil.which("whisper-cli")
        self._model_path: Optional[str] = None
        self._loaded: bool = False
        self._lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[bytes]] = None

    @property
    def backend_name(self) -> str:
        return "whisper_cpp"

    @property
    def model_id(self) -> str:
        return self.config.model_id

    @property
    def is_loaded(self) -> bool:
        return self._loaded and self._model_path is not None

    @property
    def binary_path(self) -> Optional[str]:
        if self._binary is None:
            self._binary = shutil.which("whisper-cli")
        return self._binary

    def is_available(self) -> bool:
        return self.binary_path is not None

    def load(self) -> Tuple[bool, Optional[str]]:
        """Verify binary, locate the configured local GGML model, and check size/readability."""
        if not self.binary_path:
            return False, "whisper-cli binary not found (install via: brew install whisper-cpp)."

        found = find_local_whisper_model(self.config.model_id, explicit_path=self.config.model_path)
        if not found:
            target = self.config.model_path or f"~/.jarvis/models/ggml-{self.config.model_id}.bin"
            return (
                False,
                f"Local whisper.cpp model not found for '{self.config.model_id}' (expected {target}).",
            )
        integrity = verify_model_integrity(
            self.config.model_id,
            explicit_path=found,
            compute_hash=False,
        )
        if not integrity.ok:
            return (
                False,
                integrity.error
                or f"Local whisper.cpp model '{self.config.model_id}' failed integrity check ({integrity.status}).",
            )
        self._model_path = found
        self._loaded = True
        logger.info("whisper.cpp model ready: %s", found)
        return True, None

    def unload(self) -> None:
        """Clear loaded model reference (whisper-cli runs per utterance so RAM is freed immediately)."""
        self.cancel_active()
        self._loaded = False
        self._model_path = None

    def cancel_active(self) -> None:
        with self._lock:
            proc = self._active_proc
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass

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
                audio_duration_ms=0.0,
                error_code="EMPTY_AUDIO",
                error_message="No audio samples provided for transcription.",
            )

        if not self._loaded or not self._model_path:
            ok, err = self.load()
            if not ok:
                return TranscriptResult(
                    success=False,
                    backend=self.backend_name,
                    model_id=self.model_id,
                    audio_duration_ms=audio_duration_ms,
                    error_code="MODEL_NOT_LOADED",
                    error_message=err or "STT model could not be loaded.",
                )

        if cancel_event is not None and cancel_event.is_set():
            return TranscriptResult(
                success=False,
                backend=self.backend_name,
                model_id=self.model_id,
                audio_duration_ms=audio_duration_ms,
                error_code="CANCELLED",
                error_message="Transcription cancelled before execution.",
            )

        wav_bytes = pcm_to_wav_bytes(pcm_bytes, audio_format)
        return self._run_whisper_on_wav_bytes(
            wav_bytes,
            audio_duration_ms=audio_duration_ms,
            language=language or self.config.language,
            cancel_event=cancel_event,
        )

    def transcribe_file(
        self,
        audio_path: str,
        *,
        language: Optional[str] = None,
        cancel_event: Any = None,
        audio_duration_ms: float = 0.0,
    ) -> TranscriptResult:
        """Transcribe an existing local WAV/FLAC/MP3/OGG file (used for benchmarks/smoke tests)."""
        if not os.path.isfile(audio_path):
            return TranscriptResult(
                success=False,
                backend=self.backend_name,
                model_id=self.model_id,
                audio_duration_ms=audio_duration_ms,
                error_code="FILE_NOT_FOUND",
                error_message=f"Audio file not found: {audio_path}",
            )
        if not self._loaded or not self._model_path:
            ok, err = self.load()
            if not ok:
                return TranscriptResult(
                    success=False,
                    backend=self.backend_name,
                    model_id=self.model_id,
                    audio_duration_ms=audio_duration_ms,
                    error_code="MODEL_NOT_LOADED",
                    error_message=err or "STT model could not be loaded.",
                )
        with tempfile.TemporaryDirectory(prefix="jarvis_stt_") as tmpdir:
            out_prefix = os.path.join(tmpdir, "result")
            return self._exec_whisper_cli(
                input_path=audio_path,
                out_prefix=out_prefix,
                language=language or self.config.language,
                audio_duration_ms=audio_duration_ms,
                cancel_event=cancel_event,
            )

    def _run_whisper_on_wav_bytes(
        self,
        wav_bytes: bytes,
        *,
        audio_duration_ms: float,
        language: str,
        cancel_event: Any,
    ) -> TranscriptResult:
        # Transient directory is always deleted before returning (no raw audio persistence).
        with tempfile.TemporaryDirectory(prefix="jarvis_stt_") as tmpdir:
            wav_path = os.path.join(tmpdir, "input.wav")
            out_prefix = os.path.join(tmpdir, "result")
            with open(wav_path, "wb") as fh:
                fh.write(wav_bytes)
            return self._exec_whisper_cli(
                input_path=wav_path,
                out_prefix=out_prefix,
                language=language,
                audio_duration_ms=audio_duration_ms,
                cancel_event=cancel_event,
            )

    def _exec_whisper_cli(
        self,
        *,
        input_path: str,
        out_prefix: str,
        language: str,
        audio_duration_ms: float,
        cancel_event: Any,
    ) -> TranscriptResult:
        assert self._binary and self._model_path
        cmd: List[str] = [
            self._binary,
            "-m", self._model_path,
            "-f", input_path,
            "-t", str(self.config.cpu_threads),
            "-bs", str(self.config.beam_size),
            "-l", language or "auto",
            "-ojf",  # JSON full includes token probabilities where available
            "-of", out_prefix,
            "-np",
        ]

        start = time.monotonic()
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
            )
        except OSError as exc:
            return TranscriptResult(
                success=False,
                backend=self.backend_name,
                model_id=self.model_id,
                audio_duration_ms=audio_duration_ms,
                error_code="SPAWN_ERROR",
                error_message=str(exc),
            )

        with self._lock:
            self._active_proc = proc

        try:
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=0.5)
                    return TranscriptResult(
                        success=False,
                        backend=self.backend_name,
                        model_id=self.model_id,
                        latency_ms=(time.monotonic() - start) * 1000.0,
                        audio_duration_ms=audio_duration_ms,
                        error_code="CANCELLED",
                        error_message="Transcription cancelled.",
                    )
                time.sleep(0.02)

            latency_ms = (time.monotonic() - start) * 1000.0
            json_path = f"{out_prefix}.json"
            if proc.returncode != 0 or not os.path.isfile(json_path):
                stderr = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace").strip()
                return TranscriptResult(
                    success=False,
                    backend=self.backend_name,
                    model_id=self.model_id,
                    latency_ms=latency_ms,
                    audio_duration_ms=audio_duration_ms,
                    error_code="TRANSCRIPTION_FAILED",
                    error_message=stderr[:300] or f"whisper-cli exited with code {proc.returncode}",
                )

            with open(json_path, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            return self._parse_json_output(payload, latency_ms=latency_ms, audio_duration_ms=audio_duration_ms)
        except Exception as exc:
            return TranscriptResult(
                success=False,
                backend=self.backend_name,
                model_id=self.model_id,
                latency_ms=(time.monotonic() - start) * 1000.0,
                audio_duration_ms=audio_duration_ms,
                error_code="PARSE_ERROR",
                error_message=str(exc),
            )
        finally:
            with self._lock:
                self._active_proc = None

    def _parse_json_output(
        self,
        payload: dict,
        *,
        latency_ms: float,
        audio_duration_ms: float,
    ) -> TranscriptResult:
        raw_segments = payload.get("transcription", []) or []
        segments: List[TranscriptSegment] = []
        texts: List[str] = []
        all_probs: List[float] = []

        for seg in raw_segments:
            text = str(seg.get("text", "")).strip()
            if text:
                texts.append(text)
            offsets = seg.get("offsets") or {}
            start_ms = int(offsets.get("from", 0) or 0)
            end_ms = int(offsets.get("to", 0) or 0)

            tokens = seg.get("tokens") or []
            probs = [
                float(tok["p"])
                for tok in tokens
                if isinstance(tok, dict) and isinstance(tok.get("p"), (int, float)) and not math.isnan(tok["p"])
            ]
            seg_conf = (sum(probs) / len(probs)) if probs else None
            if probs:
                all_probs.extend(probs)
            segments.append(
                TranscriptSegment(
                    start_ms=start_ms,
                    end_ms=end_ms,
                    text=text,
                    confidence=round(seg_conf, 4) if seg_conf is not None else None,
                )
            )

        full_text = " ".join(texts).strip()
        overall_conf = round(sum(all_probs) / len(all_probs), 4) if all_probs else None
        detected_lang = None
        result_meta = payload.get("result") or {}
        if isinstance(result_meta, dict):
            detected_lang = result_meta.get("language")

        effective_lang = str(detected_lang or self.config.language or "").lower()
        has_tamil_script = any("\u0b80" <= ch <= "\u0bff" for ch in full_text)
        is_tamil_or_tanglish = effective_lang.startswith("ta") or has_tamil_script or effective_lang == "auto"

        rtf = round(latency_ms / audio_duration_ms, 3) if audio_duration_ms > 0 else None
        needs_review = False
        review_reason = None
        if overall_conf is not None and overall_conf < self.config.confidence_review_threshold:
            needs_review = True
            review_reason = (
                f"Low transcription confidence ({overall_conf:.2f} < "
                f"{self.config.confidence_review_threshold:.2f})"
            )
        elif is_tamil_or_tanglish and full_text and full_text != "[BLANK_AUDIO]":
            # Phase 2 benchmark showed elevated WER on Tamil and code-switched Tanglish;
            # always require transcript confirmation before executing commands.
            needs_review = True
            review_reason = (
                "Transcript confirmation required for Tamil/Tanglish/auto-detected speech "
                "(experimental recognition accuracy)."
            )

        return TranscriptResult(
            success=True,
            text=full_text,
            language=detected_lang or self.config.language,
            confidence=overall_conf,
            segments=tuple(segments),
            backend=self.backend_name,
            model_id=self.model_id,
            latency_ms=round(latency_ms, 2),
            audio_duration_ms=round(audio_duration_ms, 2),
            rtf=rtf,
            needs_review=needs_review,
            review_reason=review_reason,
        )
