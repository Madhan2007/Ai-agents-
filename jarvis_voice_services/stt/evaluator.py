"""STT backend evaluation, WER/CER metrics, and Tamil/Tanglish readiness matrix."""

from __future__ import annotations

import shutil
from typing import Any, Dict, List

from ..contracts import HardwareProfile


def _levenshtein(seq_a: List[str], seq_b: List[str]) -> int:
    if not seq_a:
        return len(seq_b)
    if not seq_b:
        return len(seq_a)
    prev = list(range(len(seq_b) + 1))
    for i, item_a in enumerate(seq_a, start=1):
        curr = [i] + [0] * len(seq_b)
        for j, item_b in enumerate(seq_b, start=1):
            cost = 0 if item_a == item_b else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def compute_wer(reference: str, hypothesis: str) -> float:
    """Compute Word Error Rate (WER) between reference and hypothesis text."""
    ref_words = reference.lower().strip().split()
    hyp_words = hypothesis.lower().strip().split()
    if not ref_words:
        return 0.0 if not hyp_words else 1.0
    return round(_levenshtein(ref_words, hyp_words) / len(ref_words), 4)


def compute_cer(reference: str, hypothesis: str) -> float:
    """Compute Character Error Rate (CER) between reference and hypothesis text."""
    ref_chars = list(reference.lower().strip())
    hyp_chars = list(hypothesis.lower().strip())
    if not ref_chars:
        return 0.0 if not hyp_chars else 1.0
    return round(_levenshtein(ref_chars, hyp_chars) / len(ref_chars), 4)


def evaluate_stt_options(hardware: HardwareProfile) -> List[Dict[str, Any]]:
    """Evaluate local STT engines against the actual target machine."""
    has_wcpp = shutil.which("whisper-cli") is not None
    has_fw = False
    try:
        import faster_whisper  # type: ignore[import-not-found]  # noqa: F401
        has_fw = True
    except Exception:
        has_fw = False

    ram_mb = hardware.ram_total_mb
    recommended_model = "base.en" if ram_mb <= 8192 else "small"
    if hardware.is_apple_silicon:
        wcpp_note = (
            "Recommended primary on Apple Silicon (native ARM64 + Metal, "
            f"low RAM footprint for {ram_mb} MB host, no Python wheel friction on {hardware.python_version})."
        )
    else:
        wcpp_note = "Strong portable C++ option with zero Python C-extension dependency."

    return [
        {
            "backend": "whisper_cpp",
            "installed": has_wcpp,
            "recommended": hardware.is_apple_silicon or not has_fw,
            "recommended_model": recommended_model,
            "english_support": "strong (tiny.en/base.en/small.en)",
            "tamil_support": "moderate (multilingual small/medium; base is noisy on Tamil)",
            "tanglish_support": "unverified — Whisper multilingual often outputs mixed Tamil/Latin script; needs corpus benchmark",
            "license": "MIT",
            "paid_api": False,
            "note": wcpp_note,
        },
        {
            "backend": "faster_whisper",
            "installed": has_fw,
            "recommended": (not hardware.is_apple_silicon and has_fw),
            "recommended_model": "base (int8)" if ram_mb <= 8192 else "small (int8)",
            "english_support": "strong (int8 CPU)",
            "tamil_support": "moderate (multilingual small/medium; requires benchmark)",
            "tanglish_support": "unverified — code-switched Tamil-English requires fine-tuned or larger model + review gate",
            "license": "MIT (CTranslate2 MIT)",
            "paid_api": False,
            "note": (
                "CTranslate2 does not use Apple Metal GPU; on Python 3.15 prebuilt wheels may be absent. "
                "Best suited for Linux/Windows x86_64 CPU/CUDA with Python 3.10-3.13."
            ),
        },
        {
            "backend": "sherpa_onnx",
            "installed": False,
            "recommended": False,
            "recommended_model": "streaming-zipformer-en",
            "english_support": "candidate for future streaming/low-latency",
            "tamil_support": "limited community models; license check required",
            "tanglish_support": "unverified",
            "license": "Apache-2.0 (runtime; verify per model)",
            "paid_api": False,
            "note": "Deferred candidate if future always-streaming latency targets require non-Whisper models.",
        },
    ]


def evaluate_tamil_tanglish_readiness() -> Dict[str, Any]:
    """Honest assessment of Tamil and Tanglish support per PRD D04 / voice-ux.md."""
    return {
        "english": {
            "status": "supported_candidate",
            "confidence": "requires_corpus_benchmark",
            "notes": "Whisper base.en / small.en and macOS voices (Aman/Rishi/Tara en_IN, Albert/Daniel).",
        },
        "tamil": {
            "status": "experimental_unbenchmarked",
            "stt_recommendation": "Use multilingual 'small' or 'medium' (not '*.en' and avoid 'tiny' for Tamil).",
            "tts_macos_voice": "Vani (ta_IN) detected on macOS when present.",
            "caveat": "No Tamil speech corpus benchmarked yet; PRD requires 20 labeled utterances before claiming support.",
        },
        "tanglish": {
            "status": "experimental_unbenchmarked",
            "stt_behavior": (
                "Code-switched Tamil-English often fluctuates between Tamil script and Latin transliteration "
                "across utterances; deterministic command matcher must not blindly execute ambiguous output."
            ),
            "mitigation": "Enable transcript review gate and keep fallback to typed input.",
            "caveat": "Not claimed as supported until labeled Tanglish benchmark passes owner-approved thresholds.",
        },
    }
