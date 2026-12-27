"""Reproducible local hardware benchmark & smoke test for JARVIS Voice Services.

Strictly local:
- Uses official whisper.cpp GGML models from ~/.jarvis/models/ (MIT license).
- Uses macOS `say` voices (en_IN, en_US, ta_IN Vani) inside a TemporaryDirectory.
- Deletes all transient WAV audio immediately after benchmarking (NFR-02).
- Never uses paid/cloud speech APIs, camera, or video.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from jarvis_voice_services.audio.capture import FakeAudioCapture, FFmpegAudioCapture
from jarvis_voice_services.audio.devices import AudioDeviceManager
from jarvis_voice_services.audio.permissions import check_microphone_permission
from jarvis_voice_services.audio.vad import EnergyVAD
from jarvis_voice_services.config import AudioConfig, STTConfig, TTSConfig, VoiceDesktopConfig
from jarvis_voice_services.contracts import AudioFormat, TTSRequest
from jarvis_voice_services.desktop.system_info import detect_hardware_profile
from jarvis_voice_services.orchestrator.backend_adapter import JarvisCoreBackendAdapter
from jarvis_voice_services.orchestrator.pipeline import VoicePipelineOrchestrator
from jarvis_voice_services.stt.evaluator import compute_cer, compute_wer
from jarvis_voice_services.stt.whisper_cpp import WhisperCppProvider
from jarvis_voice_services.tts.macos_say import MacOSSayTTSProvider

ENGLISH_DATASET: List[Tuple[str, str, str]] = [
    ("en_01", "Samantha", "what time is it"),
    ("en_02", "Aman", "check system status"),
    ("en_03", "Rishi", "remember to review the security report"),
    ("en_04", "Samantha", "open visual studio code"),
    ("en_05", "Samantha", "cancel the current task"),
    ("en_06", "Rishi", "do not delete any project files"),
]

TAMIL_DATASET: List[Tuple[str, str, str]] = [
    ("ta_01", "Vani", "வணக்கம்"),
    ("ta_02", "Vani", "நேரம் என்ன"),
    ("ta_03", "Vani", "நன்றி"),
    ("ta_04", "Vani", "உதவி வேண்டும்"),
]

TANGLISH_DATASET: List[Tuple[str, str, str]] = [
    ("tg_01", "Rishi", "what is the time enna"),
    ("tg_02", "Aman", "status check pannu"),
    ("tg_03", "Aman", "indha note save pannu"),
    ("tg_04", "Aman", "stop pannu please"),
]


def _normalize_for_metric(text: str) -> str:
    return re.sub(r"[^\w\s\u0B80-\u0BFF]", "", text.lower()).strip()


def _synth_wav_16k(tts: MacOSSayTTSProvider, text: str, voice: str, out_wav: str) -> float:
    with tempfile.TemporaryDirectory(prefix="jarvis_bench_synth_") as tmp:
        aiff_path = os.path.join(tmp, "raw.aiff")
        ok, _ms, err = tts.synthesize_to_file(text, aiff_path, voice_id=voice, rate_wpm=175)
        if not ok:
            raise RuntimeError(f"say failed for voice={voice}: {err}")
        proc = subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", aiff_path, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", out_wav],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg convert failed: {proc.stderr}")
    with wave.open(out_wav, "rb") as wf:
        return (wf.getnframes() / wf.getframerate()) * 1000.0


def _add_noise_to_wav(src_wav: str, dst_wav: str, amplitude: float = 0.025) -> None:
    rng = random.Random(42)
    with wave.open(src_wav, "rb") as wf:
        params = wf.getparams()
        raw = wf.readframes(wf.getnframes())
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)
    noisy = []
    for s in samples:
        n = int(rng.uniform(-amplitude, amplitude) * 32767)
        val = max(-32768, min(32767, s + n))
        noisy.append(val)
    with wave.open(dst_wav, "wb") as wf:
        wf.setparams(params)
        wf.writeframes(struct.pack(f"<{len(noisy)}h", *noisy))


def _measure_whisper_rss(model_path: str, wav_path: str, language: str, threads: int = 4) -> Dict[str, Any]:
    """Run whisper-cli under macOS /usr/bin/time -l to measure peak RSS memory."""
    with tempfile.TemporaryDirectory(prefix="jarvis_rss_") as tmp:
        out_prefix = os.path.join(tmp, "out")
        cmd = [
            "/usr/bin/time", "-l",
            "whisper-cli",
            "-m", model_path,
            "-f", wav_path,
            "-t", str(threads),
            "-l", language,
            "-ojf",
            "-of", out_prefix,
            "-np",
        ]
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        wall_ms = (time.monotonic() - t0) * 1000.0
        stderr = proc.stderr or ""
        rss_match = re.search(r"(\d+)\s+maximum resident set size", stderr)
        # macOS reports maximum resident set size in bytes.
        peak_rss_mb = round(int(rss_match.group(1)) / (1024 * 1024), 2) if rss_match else None
        text = ""
        json_file = f"{out_prefix}.json"
        if os.path.isfile(json_file):
            with open(json_file, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            text = " ".join(
                str(s.get("text", "")).strip() for s in payload.get("transcription", []) if str(s.get("text", "")).strip()
            )
        return {
            "returncode": proc.returncode,
            "wall_ms": round(wall_ms, 2),
            "peak_rss_mb": peak_rss_mb,
            "text": text,
        }


def run_benchmark(models: List[str]) -> Dict[str, Any]:
    hw = detect_hardware_profile()
    tts = MacOSSayTTSProvider()
    dm = AudioDeviceManager()
    devices = dm.list_devices(refresh=True)
    mic_perm = check_microphone_permission(probe_backend=True)

    report: Dict[str, Any] = {
        "hardware": hw.to_dict(),
        "audio_devices": [d.to_dict() for d in devices],
        "microphone_permission": mic_perm.to_dict(),
        "models": {},
        "noise_robustness": {},
        "edge_checks": {},
    }

    with tempfile.TemporaryDirectory(prefix="jarvis_phase2_bench_") as workdir:
        # Prepare all synthetic utterances in transient temp dir
        prepared: Dict[str, List[Tuple[str, str, str, float]]] = {"en": [], "ta": [], "tg": []}
        for uid, voice, text in ENGLISH_DATASET:
            path = os.path.join(workdir, f"{uid}.wav")
            dur = _synth_wav_16k(tts, text, voice, path)
            prepared["en"].append((uid, text, path, dur))
        for uid, voice, text in TAMIL_DATASET:
            path = os.path.join(workdir, f"{uid}.wav")
            dur = _synth_wav_16k(tts, text, voice, path)
            prepared["ta"].append((uid, text, path, dur))
        for uid, voice, text in TANGLISH_DATASET:
            path = os.path.join(workdir, f"{uid}.wav")
            dur = _synth_wav_16k(tts, text, voice, path)
            prepared["tg"].append((uid, text, path, dur))

        # Noisy English sample + pure silence sample
        noisy_wav = os.path.join(workdir, "en_01_noisy.wav")
        _add_noise_to_wav(prepared["en"][0][2], noisy_wav, amplitude=0.03)
        silence_wav = os.path.join(workdir, "silence.wav")
        with wave.open(silence_wav, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 16000)  # 1s silence

        for model_id in models:
            stt = WhisperCppProvider(STTConfig(backend="whisper_cpp", model_id=model_id, cpu_threads=4))
            ok, err = stt.load()
            if not ok:
                report["models"][model_id] = {"available": False, "error": err}
                continue

            model_path = stt._model_path or ""
            is_en_only = model_id.endswith(".en")
            langs_to_run = [("en", "en")] if is_en_only else [("en", "en"), ("ta", "ta"), ("tg", "auto")]
            model_res: Dict[str, Any] = {
                "available": True,
                "model_path": os.path.basename(model_path),
                "model_size_mb": round(os.path.getsize(model_path) / (1024 * 1024), 2),
                "datasets": {},
            }

            for group, lang_arg in langs_to_run:
                items = []
                wers, cers, lats, rtfs = [], [], [], []
                for uid, ref, wav_path, dur_ms in prepared[group]:
                    tr = stt.transcribe_file(wav_path, language=lang_arg, audio_duration_ms=dur_ms)
                    wer = compute_wer(_normalize_for_metric(ref), _normalize_for_metric(tr.text))
                    cer = compute_cer(_normalize_for_metric(ref), _normalize_for_metric(tr.text))
                    wers.append(wer)
                    cers.append(cer)
                    lats.append(tr.latency_ms)
                    if tr.rtf is not None:
                        rtfs.append(tr.rtf)
                    items.append({
                        "id": uid,
                        "ref": ref,
                        "hyp": tr.text,
                        "wer": wer,
                        "cer": cer,
                        "latency_ms": tr.latency_ms,
                        "audio_ms": round(dur_ms, 1),
                        "rtf": tr.rtf,
                        "confidence": tr.confidence,
                        "needs_review": tr.needs_review,
                    })
                model_res["datasets"][group] = {
                    "count": len(items),
                    "avg_wer": round(sum(wers) / len(wers), 4),
                    "avg_cer": round(sum(cers) / len(cers), 4),
                    "avg_latency_ms": round(sum(lats) / len(lats), 2),
                    "avg_rtf": round(sum(rtfs) / len(rtfs), 3) if rtfs else None,
                    "items": items,
                }

            # Peak RSS measurement on en_01
            rss = _measure_whisper_rss(model_path, prepared["en"][0][2], "en", threads=4)
            model_res["peak_rss_sample"] = rss
            report["models"][model_id] = model_res

            # Noise & silence robustness on this model
            noisy_tr = stt.transcribe_file(noisy_wav, language="en", audio_duration_ms=prepared["en"][0][3])
            silent_tr = stt.transcribe_file(silence_wav, language="en", audio_duration_ms=1000.0)
            report["noise_robustness"][model_id] = {
                "noisy_ref": prepared["en"][0][1],
                "noisy_hyp": noisy_tr.text,
                "noisy_wer": compute_wer(_normalize_for_metric(prepared["en"][0][1]), _normalize_for_metric(noisy_tr.text)),
                "noisy_latency_ms": noisy_tr.latency_ms,
                "silence_hyp": silent_tr.text,
                "silence_latency_ms": silent_tr.latency_ms,
            }

        # Edge-case verification on real hardware
        edge: Dict[str, Any] = {}

        # 1. Missing model error
        bad_stt = WhisperCppProvider(STTConfig(backend="whisper_cpp", model_id="nonexistent-model-xyz"))
        ok_bad, err_bad = bad_stt.load()
        edge["model_load_error"] = {"ok": ok_bad, "error": err_bad}

        # 2. Disconnected / unknown audio device
        missing_dev, missing_err = dm.resolve_input("avfoundation:999")
        edge["missing_device_error"] = {"resolved": missing_dev, "error": missing_err}

        # 3. Audio device switching (physical External Mic -> MacBook Pro Mic)
        d1, e1 = dm.resolve_input("avfoundation:1")
        d2, e2 = dm.resolve_input("avfoundation:2")
        edge["device_switching"] = {
            "device_1": d1.name if d1 else None,
            "device_2": d2.name if d2 else None,
            "errors": [e for e in (e1, e2) if e],
        }

        # 4. Real mic capture & silence detection
        cap = FFmpegAudioCapture(vad=EnergyVAD())
        cap_res = cap.capture(max_duration_sec=0.8)
        edge["real_mic_capture"] = cap_res.to_summary_dict()

        # 5. Interruptible TTS (real macOS say stopped after 0.25s)
        cancel_ev = threading.Event()
        timer = threading.Timer(0.25, cancel_ev.set)
        timer.start()
        tts_res = tts.synthesize_and_speak(
            TTSRequest(text="Testing interruptible local speech synthesis on Apple M1 hardware. This sentence should stop early."),
            cancel_event=cancel_ev,
        )
        timer.cancel()
        edge["interruptible_tts"] = {
            "cancelled": tts_res.cancelled,
            "latency_ms": tts_res.latency_ms,
            "error_code": tts_res.error_code,
        }

        # 6. End-to-end voice turn using real Whisper + real JarvisCoreBackendAdapter (deterministic CLI)
        if models and report["models"].get(models[0], {}).get("available"):
            with wave.open(prepared["en"][0][2], "rb") as wf:
                pcm_en = wf.readframes(wf.getnframes())
            chunk_size = 3200
            chunks = [pcm_en[i:i + chunk_size] for i in range(0, len(pcm_en), chunk_size)]
            stt_e2e = WhisperCppProvider(STTConfig(backend="whisper_cpp", model_id=models[0], cpu_threads=4))
            stt_e2e.load()
            orch = VoicePipelineOrchestrator(
                config=VoiceDesktopConfig(tts=TTSConfig(muted=True)),
                capture=FakeAudioCapture(chunks=chunks, audio_format=AudioFormat()),
                stt=stt_e2e,
                tts=tts,
                backend=JarvisCoreBackendAdapter(),
            )
            turn = asyncio.run(orch.run_voice_turn(speak_response=False))
            edge["end_to_end_turn"] = {
                "success": turn.success,
                "final_state": turn.final_state.value,
                "transcript": turn.transcript.text if turn.transcript else None,
                "backend_intent": turn.core_response.intent if turn.core_response else None,
                "backend_response": turn.core_response.response_text if turn.core_response else None,
                "total_latency_ms": turn.total_latency_ms,
            }

            # 7. Cancellation during active STT
            cancel_stt_ev = threading.Event()
            cancel_stt_ev.set()
            tr_c = stt_e2e.transcribe(pcm_en, audio_format=AudioFormat(), cancel_event=cancel_stt_ev)
            edge["stt_cancellation"] = {"success": tr_c.success, "error_code": tr_c.error_code}

        report["edge_checks"] = edge

    return report


def main() -> None:
    models = sys.argv[1:] if len(sys.argv) > 1 else ["tiny.en", "base"]
    report = run_benchmark(models)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
