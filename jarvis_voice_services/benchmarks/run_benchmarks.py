#!/usr/bin/env python3
"""Reproducible benchmark and hardware smoke-test harness for JARVIS Voice & Desktop Services.

Measures real local hardware capabilities (without touching paid APIs or persisting
private recordings). All temporary synthesized audio is stored in a TemporaryDirectory
and deleted immediately after the run.

Usage:
    PYTHONPATH=. python3 jarvis_voice_services/benchmarks/run_benchmarks.py
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import subprocess
import tempfile
import time
from typing import Any, Dict, List

from jarvis_voice_services.audio.devices import detect_audio_devices
from jarvis_voice_services.audio.vad import EnergyVAD, generate_silence_pcm, generate_sine_pcm
from jarvis_voice_services.config import VoiceDesktopConfig
from jarvis_voice_services.contracts import AudioChunk, AudioFormat
from jarvis_voice_services.desktop.system_info import detect_hardware_profile, evaluate_hardware_compatibility
from jarvis_voice_services.orchestrator.backend_adapter import FakeCoreBackend
from jarvis_voice_services.orchestrator.pipeline import VoicePipelineOrchestrator
from jarvis_voice_services.audio.capture import FakeAudioCapture
from jarvis_voice_services.stt.evaluator import evaluate_stt_options, evaluate_tamil_tanglish_readiness
from jarvis_voice_services.stt.fake import FakeSTTProvider
from jarvis_voice_services.stt.whisper_cpp import WhisperCppProvider
from jarvis_voice_services.tts.fake import FakeTTSProvider
from jarvis_voice_services.tts.macos_say import MacOSSayTTSProvider


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 3)


def bench_vad() -> Dict[str, Any]:
    fmt = AudioFormat(sample_rate_hz=16000, channels=1, sample_width_bytes=2)
    vad = EnergyVAD()
    tone = generate_sine_pcm(100, amplitude=0.3, audio_format=fmt)
    silence = generate_silence_pcm(100, audio_format=fmt)
    latencies_ms: List[float] = []
    for i in range(100):
        chunk = AudioChunk(data=tone if i % 2 == 0 else silence, audio_format=fmt, duration_ms=100.0, sequence=i)
        t0 = time.perf_counter()
        vad.analyze(chunk)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
    return {
        "chunk_ms": 100,
        "iterations": len(latencies_ms),
        "p50_ms": _percentile(latencies_ms, 50),
        "p95_ms": _percentile(latencies_ms, 95),
        "mean_ms": round(statistics.mean(latencies_ms), 3),
        "max_ms": round(max(latencies_ms), 3),
    }


def bench_fake_pipeline() -> Dict[str, Any]:
    fmt = AudioFormat()
    pcm = generate_sine_pcm(400, amplitude=0.3, audio_format=fmt)
    cfg = VoiceDesktopConfig()
    cfg.orchestrator.feedback_cooldown_ms = 0
    orch = VoicePipelineOrchestrator(
        config=cfg,
        capture=FakeAudioCapture(chunks=[pcm], audio_format=fmt),
        stt=FakeSTTProvider(fixed_text="what time is it"),
        tts=FakeTTSProvider(),
        backend=FakeCoreBackend(),
    )
    latencies: List[float] = []
    for _ in range(25):
        res = asyncio.run(orch.run_voice_turn())
        latencies.append(res.total_latency_ms)
    return {
        "mode": "fake_providers_only (orchestration overhead, NOT hardware inference)",
        "iterations": len(latencies),
        "p50_ms": _percentile(latencies, 50),
        "p95_ms": _percentile(latencies, 95),
        "mean_ms": round(statistics.mean(latencies), 3),
    }


def bench_real_tts_and_optional_stt() -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "tts_synthesis": {"tested": False},
        "whisper_cpp_stt": {"tested": False},
    }
    tts = MacOSSayTTSProvider()
    if not tts.is_available():
        result["tts_synthesis"]["reason"] = "macOS say not available"
        return result

    voices = tts.list_voices()
    en_in_voices = [v.voice_id for v in voices if v.locale == "en_IN"]
    ta_in_voices = [v.voice_id for v in voices if v.locale == "ta_IN"]
    chosen_voice = "Aman" if "Aman" in en_in_voices else (voices[0].voice_id if voices else None)
    sample_phrase = "JARVIS local voice pipeline benchmark test. What time is it?"

    with tempfile.TemporaryDirectory(prefix="jarvis_bench_") as tmpdir:
        aiff_path = os.path.join(tmpdir, "sample.aiff")
        wav_path = os.path.join(tmpdir, "sample_16k.wav")
        synth_latencies: List[float] = []
        last_err = None
        for _ in range(5):
            ok, ms, err = tts.synthesize_to_file(sample_phrase, aiff_path, voice_id=chosen_voice, rate_wpm=180)
            if ok:
                synth_latencies.append(ms)
            else:
                last_err = err
        file_bytes = os.path.getsize(aiff_path) if os.path.isfile(aiff_path) else 0
        result["tts_synthesis"] = {
            "tested": bool(synth_latencies),
            "backend": "macos_say",
            "voice_used": chosen_voice,
            "total_voices_detected": len(voices),
            "en_in_voices": en_in_voices,
            "ta_in_voices": ta_in_voices,
            "iterations": len(synth_latencies),
            "p50_ms": _percentile(synth_latencies, 50),
            "p95_ms": _percentile(synth_latencies, 95),
            "output_bytes": file_bytes,
            "error": last_err,
        }

        # Convert to 16kHz mono WAV and run whisper-cli if a local GGML model exists
        wcpp = WhisperCppProvider()
        ok_model, model_err = wcpp.load()
        if ok_model and os.path.isfile(aiff_path):
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", aiff_path, "-ar", "16000", "-ac", "1", wav_path],
                check=False,
            )
            if os.path.isfile(wav_path):
                stt_res = wcpp.transcribe_file(wav_path, language="en")
                result["whisper_cpp_stt"] = {
                    "tested": True,
                    "success": stt_res.success,
                    "model_id": stt_res.model_id,
                    "text": stt_res.text,
                    "confidence": stt_res.confidence,
                    "latency_ms": stt_res.latency_ms,
                    "error": stt_res.error_message,
                }
        else:
            result["whisper_cpp_stt"] = {
                "tested": False,
                "binary_present": wcpp.is_available(),
                "reason": model_err or "No local GGML model downloaded",
            }
    return result


def main() -> None:
    t0 = time.perf_counter()
    hw = detect_hardware_profile()
    dev_t0 = time.perf_counter()
    devices = detect_audio_devices()
    dev_ms = round((time.perf_counter() - dev_t0) * 1000.0, 2)

    report = {
        "hardware": hw.to_dict(),
        "compatibility": [c.to_dict() for c in evaluate_hardware_compatibility(hw)],
        "audio_devices_detection_ms": dev_ms,
        "input_devices": [d.to_dict() for d in devices if d.kind == "input"],
        "output_devices": [d.to_dict() for d in devices if d.kind == "output"],
        "stt_evaluation": evaluate_stt_options(hw),
        "language_readiness": evaluate_tamil_tanglish_readiness(),
        "vad_benchmark": bench_vad(),
        "fake_pipeline_overhead_benchmark": bench_fake_pipeline(),
        "real_hardware_smoke": bench_real_tts_and_optional_stt(),
        "total_benchmark_ms": round((time.perf_counter() - t0) * 1000.0, 2),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
