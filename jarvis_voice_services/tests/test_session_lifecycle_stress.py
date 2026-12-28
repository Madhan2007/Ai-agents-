"""Synthetic offline lifecycle stress & race tests for PushToTalkSessionController.

Uses FakeAudioCapture, FakeSTTProvider, and FakeTTSProvider exclusively.
Never touches microphone, speaker, network, or external providers.
"""

from __future__ import annotations

import threading
import time
import unittest

from jarvis_voice_services.audio.capture import FakeAudioCapture
from jarvis_voice_services.audio.vad import generate_sine_pcm
from jarvis_voice_services.config import VoiceDesktopConfig
from jarvis_voice_services.contracts import AudioCaptureResult, AudioFormat
from jarvis_voice_services.orchestrator.session_controller import PushToTalkSessionController
from jarvis_voice_services.stt.fake import FakeSTTProvider
from jarvis_voice_services.tts.fake import FakeTTSProvider


def _make_ctrl(
    *,
    capture=None,
    stt=None,
    tts=None,
) -> PushToTalkSessionController:
    cfg = VoiceDesktopConfig()
    cfg.orchestrator.feedback_cooldown_ms = 0
    return PushToTalkSessionController(
        config=cfg,
        capture=capture or FakeAudioCapture(chunks=[generate_sine_pcm(200, amplitude=0.3)]),
        stt=stt or FakeSTTProvider(fixed_text="status", confidence=0.92),
        tts=tts or FakeTTSProvider(),
    )


class TestSessionLifecycleStress(unittest.TestCase):
    def test_cancel_during_capture_never_runs_stt_or_leaves_review(self) -> None:
        fmt = AudioFormat()
        slow_cap = FakeAudioCapture(chunks=[generate_sine_pcm(200, audio_format=fmt)] * 8, chunk_delay_sec=0.04)
        stt = FakeSTTProvider(fixed_text="should not transcribe")
        ctrl = _make_ctrl(capture=slow_cap, stt=stt)

        self.assertTrue(ctrl.start_capture()["ok"])
        time.sleep(0.05)
        ctrl.cancel("user_cancelled_capture")

        stop_res = ctrl.stop_capture_and_transcribe()
        self.assertFalse(stop_res["ok"])
        self.assertEqual(stop_res["error_code"], "NO_ACTIVE_CAPTURE")
        self.assertEqual(stt.call_count, 0)
        self.assertIsNone(ctrl.get_status()["pending_transcript"])
        self.assertEqual(ctrl.consume_review()["error_code"], "NO_PENDING_REVIEW")

    def test_cancel_during_transcription_blocks_review_and_submission(self) -> None:
        stt = FakeSTTProvider(fixed_text="secret stale command", delay_sec=0.25)
        ctrl = _make_ctrl(stt=stt)

        self.assertTrue(ctrl.start_capture()["ok"])
        res_holder: dict = {}

        def _stop() -> None:
            res_holder["res"] = ctrl.stop_capture_and_transcribe()

        t = threading.Thread(target=_stop, daemon=True)
        t.start()
        time.sleep(0.06)
        ctrl.cancel("cancelled_mid_stt")
        t.join(timeout=2.0)

        self.assertFalse(t.is_alive())
        self.assertFalse(res_holder["res"]["ok"])
        self.assertTrue(res_holder["res"].get("cancelled"))
        self.assertEqual(res_holder["res"]["state"], "cancelled")
        self.assertIsNone(ctrl.get_status()["pending_transcript"])
        self.assertEqual(ctrl.consume_review()["error_code"], "NO_PENDING_REVIEW")

    def test_cancel_and_estop_during_review_block_submission(self) -> None:
        ctrl = _make_ctrl()
        self.assertTrue(ctrl.start_capture()["ok"])
        self.assertEqual(ctrl.stop_capture_and_transcribe()["state"], "review")

        ctrl.cancel("user_cancelled_review")
        self.assertIsNone(ctrl.get_status()["pending_transcript"])
        self.assertEqual(ctrl.consume_review()["error_code"], "NO_PENDING_REVIEW")

        # Now test E-stop during review
        self.assertTrue(ctrl.start_capture()["ok"])
        self.assertEqual(ctrl.stop_capture_and_transcribe()["state"], "review")
        ctrl.set_emergency_stopped(True, reason="estop_review")
        self.assertIsNone(ctrl.get_status()["pending_transcript"])
        self.assertEqual(ctrl.consume_review()["error_code"], "EMERGENCY_STOPPED")
        self.assertEqual(ctrl.speak("must not speak")["error_code"], "EMERGENCY_STOPPED")

    def test_mute_during_speaking_and_during_turn_prevents_audio(self) -> None:
        tts = FakeTTSProvider(delay_sec=0.35)
        ctrl = _make_ctrl(tts=tts)

        holder: dict = {}
        t = threading.Thread(target=lambda: holder.setdefault("res", ctrl.speak("hello world")), daemon=True)
        t.start()
        time.sleep(0.05)
        ctrl.set_muted(True)
        t.join(timeout=2.0)

        self.assertFalse(t.is_alive())
        self.assertTrue(holder["res"].get("cancelled"))
        self.assertGreaterEqual(tts.stop_count, 1)

        # While muted, subsequent turns can still transcribe & review, but speak() skips truthfully.
        self.assertTrue(ctrl.start_capture()["ok"])
        self.assertEqual(ctrl.stop_capture_and_transcribe()["state"], "review")
        self.assertTrue(ctrl.consume_review()["accepted"])
        muted_speak = ctrl.speak("reply while muted")
        self.assertTrue(muted_speak["ok"])
        self.assertTrue(muted_speak["skipped"])
        self.assertEqual(muted_speak["chars_spoken"], 0)

    def test_repeated_estop_and_resume_cycles_stay_clean(self) -> None:
        ctrl = _make_ctrl()
        for i in range(3):
            ctrl.set_emergency_stopped(True, reason=f"estop-{i}")
            ctrl.set_emergency_stopped(True, reason=f"estop-dup-{i}")
            self.assertTrue(ctrl.get_status()["emergency_stopped"])
            self.assertIsNone(ctrl.get_status()["pending_transcript"])
            self.assertEqual(ctrl.start_capture()["error_code"], "EMERGENCY_STOPPED")

            ctrl.set_emergency_stopped(False)
            ctrl.set_emergency_stopped(False)
            self.assertFalse(ctrl.get_status()["emergency_stopped"])
            self.assertEqual(ctrl.state, "idle")

        # Fresh turn still succeeds cleanly after repeated cycles.
        self.assertTrue(ctrl.start_capture()["ok"])
        self.assertEqual(ctrl.stop_capture_and_transcribe()["state"], "review")
        self.assertTrue(ctrl.consume_review()["ok"])
        self.assertEqual(ctrl.finish_processing()["state"], "idle")

    def test_concurrent_start_stop_and_review_are_single_winner(self) -> None:
        fmt = AudioFormat()
        slow_cap = FakeAudioCapture(chunks=[generate_sine_pcm(150, audio_format=fmt)] * 4, chunk_delay_sec=0.02)
        stt = FakeSTTProvider(fixed_text="check status", delay_sec=0.04)
        ctrl = _make_ctrl(capture=slow_cap, stt=stt)

        # 10 concurrent start_capture calls -> exactly 1 winner
        start_results: list[dict] = []
        lock = threading.Lock()
        barrier = threading.Barrier(10)

        def _try_start() -> None:
            barrier.wait()
            res = ctrl.start_capture()
            with lock:
                start_results.append(res)

        threads = [threading.Thread(target=_try_start) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=2.0)

        winners = [r for r in start_results if r.get("ok")]
        busy = [r for r in start_results if r.get("error_code") == "SESSION_BUSY"]
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(busy), 9)

        # Stop mid-capture with manual stop_event should retain captured audio and enter REVIEW.
        time.sleep(0.05)

        # 3 concurrent stop_capture_and_transcribe calls -> exactly 1 winner
        stop_results: list[dict] = []
        stop_barrier = threading.Barrier(3)

        def _try_stop() -> None:
            stop_barrier.wait()
            res = ctrl.stop_capture_and_transcribe()
            with lock:
                stop_results.append(res)

        stop_threads = [threading.Thread(target=_try_stop) for _ in range(3)]
        for t in stop_threads:
            t.start()
        for t in stop_threads:
            t.join(timeout=2.0)

        self.assertEqual(sum(1 for r in stop_results if r.get("ok")), 1)
        self.assertEqual(sum(1 for r in stop_results if r.get("error_code") == "NO_ACTIVE_CAPTURE"), 2)
        self.assertEqual(stt.call_count, 1)

        # 5 concurrent consume_review calls -> exactly 1 winner (no double dispatch)
        rev_results: list[dict] = []
        rev_barrier = threading.Barrier(5)

        def _try_review() -> None:
            rev_barrier.wait()
            res = ctrl.consume_review()
            with lock:
                rev_results.append(res)

        rev_threads = [threading.Thread(target=_try_review) for _ in range(5)]
        for t in rev_threads:
            t.start()
        for t in rev_threads:
            t.join(timeout=2.0)

        self.assertEqual(sum(1 for r in rev_results if r.get("ok") and r.get("accepted")), 1)
        self.assertEqual(sum(1 for r in rev_results if r.get("error_code") == "NO_PENDING_REVIEW"), 4)

    def test_stale_cancelled_stt_cannot_overwrite_new_turn_after_resume(self) -> None:
        """Reproduces cross-turn cancel_event / state overwrite race."""
        first_started = threading.Event()
        release_first = threading.Event()

        class _SlowFirstSTT(FakeSTTProvider):
            def __init__(self) -> None:
                super().__init__(fixed_text="new turn text")
                self._n = 0

            def transcribe(self, pcm_bytes, *, audio_format, language=None, cancel_event=None):
                self._n += 1
                if self._n == 1:
                    first_started.set()
                    release_first.wait(timeout=2.0)
                    # Intentionally ignore cancel_event once released to simulate a
                    # non-cooperative backend returning late after E-stop + resume.
                    self.fixed_text = "STALE_CANCELLED_TRANSCRIPT"
                    return super().transcribe(pcm_bytes, audio_format=audio_format, language=language, cancel_event=None)
                self.fixed_text = "NEW_TURN_TRANSCRIPT"
                return super().transcribe(pcm_bytes, audio_format=audio_format, language=language, cancel_event=cancel_event)

        ctrl = _make_ctrl(stt=_SlowFirstSTT())
        self.assertTrue(ctrl.start_capture()["ok"])
        turn1_holder: dict = {}
        t1 = threading.Thread(target=lambda: turn1_holder.setdefault("res", ctrl.stop_capture_and_transcribe()), daemon=True)
        t1.start()
        self.assertTrue(first_started.wait(timeout=1.0))

        # E-stop cancels Turn 1, then user immediately resumes and starts Turn 2.
        ctrl.set_emergency_stopped(True, reason="estop_mid_stt")
        ctrl.set_emergency_stopped(False)
        self.assertTrue(ctrl.start_capture()["ok"])

        # Now Turn 1's late STT thread returns!
        release_first.set()
        t1.join(timeout=2.0)

        self.assertFalse(turn1_holder["res"]["ok"])
        self.assertTrue(turn1_holder["res"].get("cancelled"))
        # Turn 2 must NOT be clobbered into 'cancelled' or hold STALE_CANCELLED_TRANSCRIPT.
        st = ctrl.get_status()
        self.assertEqual(st["state"], "listening", f"Stale Turn 1 clobbered Turn 2 state: {st}")
        self.assertIsNone(st["pending_transcript"])

    def test_exceptions_in_capture_stt_and_tts_remain_visible(self) -> None:
        class _ExplodingCapture(FakeAudioCapture):
            def capture(self, **_kwargs):
                raise RuntimeError("boom capture")

        ctrl_cap = _make_ctrl(capture=_ExplodingCapture())
        self.assertTrue(ctrl_cap.start_capture()["ok"])
        r_cap = ctrl_cap.stop_capture_and_transcribe()
        self.assertFalse(r_cap["ok"])
        self.assertEqual(r_cap["state"], "error")
        self.assertEqual(r_cap["error_code"], "CAPTURE_EXCEPTION")
        self.assertIn("boom capture", r_cap["error_message"])
        self.assertEqual(ctrl_cap.get_status()["error_code"], "CAPTURE_EXCEPTION")

        class _ExplodingSTT(FakeSTTProvider):
            def transcribe(self, *_args, **_kwargs):
                raise RuntimeError("boom stt")

        ctrl_stt = _make_ctrl(stt=_ExplodingSTT())
        self.assertTrue(ctrl_stt.start_capture()["ok"])
        r_stt = ctrl_stt.stop_capture_and_transcribe()
        self.assertFalse(r_stt["ok"])
        self.assertEqual(r_stt["state"], "error")
        self.assertEqual(r_stt["error_code"], "STT_EXCEPTION")
        self.assertIn("boom stt", r_stt["error_message"])
        self.assertIsNone(ctrl_stt.get_status()["pending_transcript"])

        class _ExplodingTTS(FakeTTSProvider):
            def synthesize_and_speak(self, *_args, **_kwargs):
                raise RuntimeError("boom tts")

        ctrl_tts = _make_ctrl(tts=_ExplodingTTS())
        r_tts = ctrl_tts.speak("hello")
        self.assertFalse(r_tts["ok"])
        self.assertEqual(r_tts["state"], "error")
        self.assertEqual(r_tts["error_code"], "TTS_EXCEPTION")
        self.assertIn("boom tts", r_tts["error_message"])

        # Raw audio cleanup: failed/cancelled turns must never expose pcm_bytes.
        ctrl_clean = _make_ctrl(
            capture=FakeAudioCapture(chunks=[generate_sine_pcm(200, amplitude=0.3)])
        )
        self.assertTrue(ctrl_clean.start_capture()["ok"])
        out = ctrl_clean.stop_capture_and_transcribe()
        self.assertNotIn("pcm_bytes", str(out))
        self.assertNotIn("pcm_bytes", str(ctrl_clean.get_status()))
        self.assertIsNone(ctrl_clean._capture_result)


if __name__ == "__main__":
    unittest.main()
