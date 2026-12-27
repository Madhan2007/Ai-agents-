"""Release readiness regression tests for JARVIS Voice Services."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import threading
import unittest

from jarvis_voice_services.audio.capture import FakeAudioCapture
from jarvis_voice_services.audio.permissions import get_first_launch_permission_guidance
from jarvis_voice_services.config import STTConfig, VoiceDesktopConfig
from jarvis_voice_services.contracts import AudioFormat, TTSRequest, VoiceSessionState
from jarvis_voice_services.orchestrator.backend_adapter import FakeCoreBackend
from jarvis_voice_services.orchestrator.pipeline import VoicePipelineOrchestrator
from jarvis_voice_services.stt.integrity import (
    OFFICIAL_WHISPER_MODELS,
    check_runtime_dependencies,
    verify_model_integrity,
)
from jarvis_voice_services.stt.whisper_cpp import WhisperCppProvider
from jarvis_voice_services.tts.fake import FakeTTSProvider


class TestReleaseReadiness(unittest.TestCase):
    def test_default_model_is_whisper_base(self) -> None:
        self.assertEqual(STTConfig().model_id, "base")
        self.assertTrue(OFFICIAL_WHISPER_MODELS["base"].recommended_for_m1)

    def test_model_integrity_missing_and_size_mismatch_and_custom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = verify_model_integrity("base", search_dirs=(tmp,))
            self.assertFalse(missing.ok)
            self.assertEqual(missing.status, "missing")
            self.assertIn("setup_macos_voice.sh", missing.remediation or "")

            bad_file = os.path.join(tmp, "ggml-base.bin")
            with open(bad_file, "wb") as fh:
                fh.write(b"corrupt")
            mismatch = verify_model_integrity("base", search_dirs=(tmp,))
            self.assertFalse(mismatch.ok)
            self.assertEqual(mismatch.status, "size_mismatch")

            custom_file = os.path.join(tmp, "ggml-custom.bin")
            with open(custom_file, "wb") as fh:
                fh.write(b"x" * 16)
            custom = verify_model_integrity("custom", search_dirs=(tmp,))
            self.assertTrue(custom.ok)
            self.assertEqual(custom.status, "unverified_custom")

    def test_real_installed_base_model_integrity_if_present(self) -> None:
        res = verify_model_integrity("base", compute_hash=True)
        if res.status == "missing":
            self.skipTest("ggml-base.bin not installed on this host")
        self.assertTrue(res.ok)
        self.assertEqual(res.status, "verified")
        self.assertEqual(res.sha256, OFFICIAL_WHISPER_MODELS["base"].expected_sha256)

    def test_runtime_dependencies_and_first_launch_guidance(self) -> None:
        deps = check_runtime_dependencies()
        self.assertIn("binaries", deps)
        self.assertIn("Typed text input", str(deps["fallback"]))

        guidance = get_first_launch_permission_guidance()
        self.assertGreaterEqual(len(guidance["steps"]), 2)
        self.assertTrue(any("no always-on" in g.lower() for g in guidance["privacy_guarantees"]))

    def test_tamil_and_tanglish_require_transcript_confirmation(self) -> None:
        stt = WhisperCppProvider(STTConfig(model_id="base", language="en"))
        # High-confidence Tamil script output must still require confirmation
        tamil_payload = {
            "result": {"language": "ta"},
            "transcription": [
                {"text": "நேரம் என்ன", "offsets": {"from": 0, "to": 1000}, "tokens": [{"p": 0.99}]}
            ],
        }
        tr_ta = stt._parse_json_output(tamil_payload, latency_ms=200.0, audio_duration_ms=1000.0)
        self.assertTrue(tr_ta.needs_review)
        self.assertIn("Tamil", tr_ta.review_reason or "")

        # Auto-detected Tanglish output must require confirmation even with high token probability
        auto_payload = {
            "result": {"language": "auto"},
            "transcription": [
                {"text": "status check pannu", "offsets": {"from": 0, "to": 1000}, "tokens": [{"p": 0.95}]}
            ],
        }
        tr_auto = stt._parse_json_output(auto_payload, latency_ms=200.0, audio_duration_ms=1000.0)
        self.assertTrue(tr_auto.needs_review)

        # High-confidence English output should NOT force review
        en_payload = {
            "result": {"language": "en"},
            "transcription": [
                {"text": "what time is it", "offsets": {"from": 0, "to": 1000}, "tokens": [{"p": 0.95}]}
            ],
        }
        tr_en = stt._parse_json_output(en_payload, latency_ms=200.0, audio_duration_ms=1000.0)
        self.assertFalse(tr_en.needs_review)

    def test_emergency_stop_cancels_active_turn(self) -> None:
        speech_chunk = b"\x00\x30" * 1600
        capture = FakeAudioCapture(chunks=[speech_chunk] * 10, audio_format=AudioFormat(), chunk_delay_sec=0.05)
        from jarvis_voice_services.stt.fake import FakeSTTProvider

        orch = VoicePipelineOrchestrator(
            config=VoiceDesktopConfig(),
            capture=capture,
            stt=FakeSTTProvider(),
            tts=FakeTTSProvider(),
            backend=FakeCoreBackend(),
        )

        async def _run():
            timer = threading.Timer(0.08, lambda: orch.cancel("emergency_stop"))
            timer.start()
            try:
                return await orch.run_voice_turn()
            finally:
                timer.cancel()

        res = asyncio.run(_run())
        self.assertTrue(res.cancelled)
        self.assertEqual(res.final_state, VoiceSessionState.CANCELLED)

    def test_human_corpus_template_has_60_unrecorded_honest_prompts(self) -> None:
        path = os.path.join(
            os.path.dirname(__file__), "..", "benchmarks", "human_corpus_template.json"
        )
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["status"], "unrecorded_template")
        utterances = data["utterances"]
        by_group = {"en": 0, "ta": 0, "tanglish": 0}
        for u in utterances:
            by_group[u["language_group"]] += 1
            self.assertFalse(u["recorded"], "Template must not fabricate human recordings")
            self.assertIsNone(u["wer"])
            self.assertIsNone(u["cer"])
            self.assertIsNone(u["hypothesis"])
        self.assertGreaterEqual(by_group["en"], 20)
        self.assertGreaterEqual(by_group["ta"], 20)
        self.assertGreaterEqual(by_group["tanglish"], 20)


if __name__ == "__main__":
    unittest.main()
