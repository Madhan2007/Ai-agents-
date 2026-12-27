"""Guided interactive human-speech benchmark runner (60 labeled utterances).

- Strictly local: captures from a consented physical microphone, runs local whisper.cpp,
  computes WER/CER/RTF/latency, and discards raw audio immediately.
- Never fabricates results: skips unrecorded prompts explicitly.
- Save results to a local untracked path (do NOT commit personal data to a public repo).

Usage:
  PYTHONPATH=. python3 jarvis_voice_services/scripts/guided_human_benchmark.py --group en --limit 5
  PYTHONPATH=. python3 jarvis_voice_services/scripts/guided_human_benchmark.py --group all --model base
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from typing import Any, Dict, List

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from jarvis_voice_services.audio.capture import FFmpegAudioCapture
from jarvis_voice_services.audio.devices import AudioDeviceManager
from jarvis_voice_services.audio.vad import EnergyVAD
from jarvis_voice_services.config import AudioConfig, STTConfig
from jarvis_voice_services.stt.evaluator import compute_cer, compute_wer
from jarvis_voice_services.stt.integrity import verify_model_integrity
from jarvis_voice_services.stt.whisper_cpp import WhisperCppProvider

TEMPLATE_PATH = os.path.join(
    os.path.dirname(__file__), "..", "benchmarks", "human_corpus_template.json"
)


def _normalize(text: str) -> str:
    return re.sub(r"[^\w\s\u0B80-\u0BFF]", "", text.lower()).strip()


def run_guided(args: argparse.Namespace) -> int:
    with open(TEMPLATE_PATH, "r", encoding="utf-8") as fh:
        corpus = json.load(fh)

    integrity = verify_model_integrity(args.model, compute_hash=True)
    if not integrity.ok:
        print(f"ERROR: Model '{args.model}' failed integrity check: {integrity.error}")
        if integrity.remediation:
            print(f"Fix: {integrity.remediation}")
        return 1

    dm = AudioDeviceManager()
    resolved, err = dm.resolve_input(args.device_id)
    if err or resolved is None:
        print(f"ERROR: {err or 'No microphone available.'}")
        return 1

    print(f"Using physical microphone: {resolved.name} ({resolved.device_id})")
    print(f"Using verified local model: {integrity.path} (sha256={str(integrity.sha256)[:12]}...)")
    print("Privacy: Raw microphone audio is held transiently and deleted immediately after each prompt.")

    items: List[Dict[str, Any]] = [
        u for u in corpus["utterances"]
        if args.group == "all" or u["language_group"] == args.group
    ]
    if args.limit > 0:
        items = items[: args.limit]

    stt = WhisperCppProvider(STTConfig(backend="whisper_cpp", model_id=args.model, cpu_threads=4))
    stt.load()
    capture = FFmpegAudioCapture(
        config=AudioConfig(input_device_id=resolved.device_id, recording_timeout_sec=args.max_sec),
        vad=EnergyVAD(),
        device_manager=dm,
    )

    results: List[Dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        print(f"\n[{idx}/{len(items)}] ({item['id']} / {item['language_group']} / {item['condition']})")
        print(f'Prompt: "{item["prompt"]}"')
        cmd = input("Press Enter to record (or 's' to skip, 'q' to quit): ").strip().lower()
        if cmd == "q":
            break
        if cmd == "s":
            continue

        print("Listening... speak naturally now.")
        cap_res = capture.capture(device_id=resolved.device_id, max_duration_sec=args.max_sec)
        if not cap_res.success or not cap_res.pcm_bytes:
            print(f"Capture skipped ({cap_res.error_code or 'no_speech'}): {cap_res.error_message or 'no speech detected'}")
            continue

        tr = stt.transcribe(
            cap_res.pcm_bytes,
            audio_format=cap_res.audio_format,
            language=item["whisper_lang"],
        )
        # Immediately drop reference to raw PCM.
        cap_res.pcm_bytes = b""

        wer = compute_wer(_normalize(item["prompt"]), _normalize(tr.text))
        cer = compute_cer(_normalize(item["prompt"]), _normalize(tr.text))
        print(f'  Hypothesis:   "{tr.text}"')
        print(f"  WER={wer:.3f} CER={cer:.3f} latency={tr.latency_ms:.0f}ms rtf={tr.rtf} review={tr.needs_review}")

        results.append({
            "id": item["id"],
            "language_group": item["language_group"],
            "condition": item["condition"],
            "prompt": item["prompt"],
            "hypothesis": tr.text,
            "wer": wer,
            "cer": cer,
            "latency_ms": tr.latency_ms,
            "audio_duration_ms": tr.audio_duration_ms,
            "rtf": tr.rtf,
            "confidence": tr.confidence,
            "needs_review": tr.needs_review,
        })

    if not results:
        print("\nNo human utterances recorded. Exiting without writing fabricated metrics.")
        return 0

    output_path = args.output or os.path.join(
        os.path.expanduser("~/.jarvis"), f"human_voice_benchmark_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    )
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    summary = {
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "model_id": args.model,
        "device_name": resolved.name,
        "count": len(results),
        "results": results,
    }
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)
    print(f"\nSaved {len(results)} human benchmark results to {output_path} (keep private — do not commit).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Guided human-speech benchmark for JARVIS Voice")
    parser.add_argument("--group", choices=["en", "ta", "tanglish", "all"], default="en")
    parser.add_argument("--model", default="base")
    parser.add_argument("--device-id", default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--max-sec", type=float, default=8.0)
    parser.add_argument("--output", default=None)
    return run_guided(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
