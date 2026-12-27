"""Unit tests for STT and TTS contracts, failure modes, and speech queue."""

from __future__ import annotations

import threading
import unittest

from jarvis_voice_services.audio.vad import generate_sine_pcm
from jarvis_voice_services.config import STTConfig
from jarvis_voice_services.contracts import AudioFormat, TTSRequest
from jarvis_voice_services.stt.evaluator import compute_cer, compute_wer, evaluate_tamil_tanglish_readiness
from jarvis_voice_services.stt.fake import FakeSTTProvider
from jarvis_voice_services.stt.faster_whisper import FasterWhisperProvider
from jarvis_voice_services.stt.whisper_cpp import WhisperCppProvider
from jarvis_voice_services.tts.fake import FakeTTSProvider
from jarvis_voice_services.tts.queue import SpeechQueueManager


class TestSTTAndTTS(unittest.TestCase):
    def test_stt_load_unload_failure_and_empty_audio(self) -> None:
        fmt = AudioFormat()
        pcm = generate_sine_pcm(400, amplitude=0.25, audio_format=fmt)

        stt = FakeSTTProvider(fixed_text="open calculator", confidence=0.91)
        ok, err = stt.load()
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertTrue(stt.is_loaded)

        res = stt.transcribe(pcm, audio_format=fmt)
        self.assertTrue(res.success)
        self.assertEqual(res.text, "open calculator")
        self.assertAlmostEqual(res.confidence or 0.0, 0.91, places=2)
        self.assertFalse(res.needs_review)

        # Unload works cleanly
        stt.unload()
        self.assertFalse(stt.is_loaded)

        # Empty audio fails cleanly
        res_empty = stt.transcribe(b"", audio_format=fmt)
        self.assertFalse(res_empty.success)
        self.assertEqual(res_empty.error_code, "EMPTY_AUDIO")

        # Low confidence triggers review flag
        stt_low = FakeSTTProvider(fixed_text="maybe delete", confidence=0.40, review_threshold=0.65)
        res_low = stt_low.transcribe(pcm, audio_format=fmt)
        self.assertTrue(res_low.needs_review)

        # Model load failure handled cleanly
        stt_bad = FakeSTTProvider(fail_load=True)
        res_bad = stt_bad.transcribe(pcm, audio_format=fmt)
        self.assertFalse(res_bad.success)
        self.assertEqual(res_bad.error_code, "MODEL_LOAD_FAILED")

    def test_whisper_cpp_json_parsing_and_missing_model(self) -> None:
        provider = WhisperCppProvider(STTConfig(model_id="definitely-missing-model", confidence_review_threshold=0.7))
        ok, err = provider.load()
        self.assertFalse(ok)
        self.assertIsNotNone(err)

        payload = {
            "result": {"language": "en"},
            "transcription": [
                {
                    "offsets": {"from": 0, "to": 1200},
                    "text": " what time is it",
                    "tokens": [{"p": 0.95}, {"p": 0.85}, {"p": 0.90}],
                }
            ],
        }
        parsed = provider._parse_json_output(payload, latency_ms=420.0, audio_duration_ms=1200.0)
        self.assertTrue(parsed.success)
        self.assertEqual(parsed.text, "what time is it")
        self.assertEqual(parsed.language, "en")
        self.assertAlmostEqual(parsed.confidence or 0.0, 0.9, places=3)
        self.assertAlmostEqual(parsed.rtf or 0.0, 0.35, places=2)
        self.assertFalse(parsed.needs_review)

    def test_faster_whisper_handles_missing_dependency_gracefully(self) -> None:
        fw = FasterWhisperProvider(STTConfig(backend="faster_whisper", model_id="base"))
        if not fw.is_available():
            ok, err = fw.load()
            self.assertFalse(ok)
            self.assertIn("faster-whisper", err or "")

    def test_wer_cer_and_tamil_readiness_are_honest(self) -> None:
        self.assertEqual(compute_wer("what time is it", "what time is it"), 0.0)
        self.assertEqual(compute_wer("what time is it", "what is it"), 0.25)
        self.assertEqual(compute_cer("jarvis", "jarvis"), 0.0)
        self.assertGreater(compute_cer("jarvis", "jarvs"), 0.0)

        readiness = evaluate_tamil_tanglish_readiness()
        self.assertEqual(readiness["tamil"]["status"], "experimental_unbenchmarked")
        self.assertEqual(readiness["tanglish"]["status"], "experimental_unbenchmarked")

    def test_tts_queue_priority_interrupt_and_cancel(self) -> None:
        tts = FakeTTSProvider()
        queue = SpeechQueueManager(tts, max_queue_size=4)
        ok, _ = queue.enqueue(TTSRequest(text="low priority", priority=0))
        self.assertTrue(ok)
        ok, _ = queue.enqueue(TTSRequest(text="urgent alert", priority=10))
        self.assertTrue(ok)

        results = queue.drain()
        self.assertEqual(len(results), 2)
        self.assertEqual(tts.spoken_requests[0].text, "urgent alert")
        self.assertEqual(tts.spoken_requests[1].text, "low priority")

        # Cancel mid-flight
        slow_tts = FakeTTSProvider(delay_sec=0.5)
        slow_q = SpeechQueueManager(slow_tts)
        slow_q.enqueue(TTSRequest(text="long sentence one"))
        slow_q.enqueue(TTSRequest(text="long sentence two"))
        cancel_ev = threading.Event()
        threading.Timer(0.05, lambda: (cancel_ev.set(), slow_q.stop_and_clear())).start()
        res = slow_q.speak_next(cancel_event=cancel_ev)
        self.assertIsNotNone(res)
        self.assertTrue(res.cancelled)
        self.assertEqual(slow_q.pending_count(), 0)

    def test_tts_unavailable_and_empty_text(self) -> None:
        tts = FakeTTSProvider(available=False)
        res = tts.synthesize_and_speak(TTSRequest(text="hello"))
        self.assertFalse(res.success)
        self.assertEqual(res.error_code, "TTS_UNAVAILABLE")

        tts_ok = FakeTTSProvider()
        res_empty = tts_ok.synthesize_and_speak(TTSRequest(text="   "))
        self.assertFalse(res_empty.success)
        self.assertEqual(res_empty.error_code, "EMPTY_TEXT")


if __name__ == "__main__":
    unittest.main()
