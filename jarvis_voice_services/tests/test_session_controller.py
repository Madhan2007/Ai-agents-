"""Offline synthetic/fake tests for PushToTalkSessionController."""

from __future__ import annotations

import threading
import time
import unittest

from jarvis_voice_services.audio.capture import FakeAudioCapture
from jarvis_voice_services.audio.devices import AudioDeviceManager
from jarvis_voice_services.audio.vad import generate_silence_pcm, generate_sine_pcm
from jarvis_voice_services.config import VoiceDesktopConfig
from jarvis_voice_services.contracts import AudioDevice, AudioFormat
from jarvis_voice_services.orchestrator.session_controller import PushToTalkSessionController
from jarvis_voice_services.stt.fake import FakeSTTProvider
from jarvis_voice_services.tts.fake import FakeTTSProvider


def _make_controller(
    *,
    capture=None,
    stt=None,
    tts=None,
    device_manager=None,
    config=None,
) -> PushToTalkSessionController:
    cfg = config or VoiceDesktopConfig()
    cfg.orchestrator.feedback_cooldown_ms = 0
    return PushToTalkSessionController(
        config=cfg,
        capture=capture or FakeAudioCapture(chunks=[generate_sine_pcm(300, amplitude=0.3)]),
        stt=stt or FakeSTTProvider(fixed_text="what time is it", confidence=0.91),
        tts=tts or FakeTTSProvider(),
        device_manager=device_manager,
    )


class TestPushToTalkSessionController(unittest.TestCase):
    def test_full_two_phase_ptt_review_edit_speak_flow(self) -> None:
        tts = FakeTTSProvider()
        ctrl = _make_controller(tts=tts)

        st0 = ctrl.get_status()
        self.assertEqual(st0["state"], "idle")
        self.assertFalse(st0["microphone_active"])
        self.assertIsNone(st0["pending_transcript"])

        started = ctrl.start_capture(language="en")
        self.assertTrue(started["ok"])
        self.assertEqual(started["state"], "listening")
        self.assertTrue(ctrl.get_status()["microphone_active"])

        # Stop & transcribe MUST halt in REVIEW (never auto-dispatch to Core)
        stopped = ctrl.stop_capture_and_transcribe()
        self.assertTrue(stopped["ok"])
        self.assertEqual(stopped["state"], "review")
        self.assertTrue(stopped["review_required"])
        self.assertEqual(stopped["transcript"]["text"], "what time is it")
        self.assertNotIn("pcm_bytes", stopped.get("capture", {}))
        self.assertEqual(ctrl.get_status()["state"], "review")

        # User edits transcript before confirming
        reviewed = ctrl.consume_review(edited_text="what time is it right now", accepted=True)
        self.assertTrue(reviewed["ok"])
        self.assertTrue(reviewed["accepted"])
        self.assertTrue(reviewed["edited"])
        self.assertEqual(reviewed["source"], "voice")
        self.assertEqual(reviewed["text"], "what time is it right now")
        self.assertEqual(ctrl.get_status()["state"], "processing")
        self.assertIsNone(ctrl.get_status()["pending_transcript"])

        # Optional TTS playback
        spoken = ctrl.speak("It is 10:30 AM.")
        self.assertTrue(spoken["ok"])
        self.assertEqual(spoken["state"], "idle")
        self.assertEqual(len(tts.spoken_requests), 1)
        self.assertEqual(ctrl.get_status()["state"], "idle")

    def test_review_rejection_and_empty_edit_and_no_pending_review(self) -> None:
        ctrl = _make_controller()
        self.assertEqual(ctrl.consume_review()["error_code"], "NO_PENDING_REVIEW")

        self.assertTrue(ctrl.start_capture()["ok"])
        self.assertEqual(ctrl.stop_capture_and_transcribe()["state"], "review")
        rej = ctrl.consume_review(accepted=False)
        self.assertTrue(rej["ok"])
        self.assertFalse(rej["accepted"])
        self.assertEqual(ctrl.state, "idle")
        self.assertIsNone(ctrl.get_status()["pending_transcript"])

        self.assertTrue(ctrl.start_capture()["ok"])
        self.assertEqual(ctrl.stop_capture_and_transcribe()["state"], "review")
        empty = ctrl.consume_review(edited_text="   ", accepted=True)
        self.assertFalse(empty["ok"])
        self.assertEqual(empty["error_code"], "EMPTY_TRANSCRIPT")
        self.assertEqual(ctrl.state, "idle")

    def test_no_speech_and_empty_transcript_return_idle(self) -> None:
        ctrl_silent = _make_controller(capture=FakeAudioCapture(chunks=[generate_silence_pcm(300)]))
        self.assertTrue(ctrl_silent.start_capture()["ok"])
        res = ctrl_silent.stop_capture_and_transcribe()
        self.assertTrue(res["ok"])
        self.assertEqual(res["state"], "idle")
        self.assertEqual(res["error_code"], "NO_SPEECH")
        self.assertFalse(res["review_required"])

        ctrl_empty_stt = _make_controller(stt=FakeSTTProvider(fixed_text="   "))
        self.assertTrue(ctrl_empty_stt.start_capture()["ok"])
        res2 = ctrl_empty_stt.stop_capture_and_transcribe()
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["state"], "idle")
        self.assertEqual(res2["error_code"], "EMPTY_TRANSCRIPT")

    def test_fail_closed_busy_device_stt_and_config_guards(self) -> None:
        # Overlapping capture -> SESSION_BUSY
        fmt = AudioFormat()
        slow_cap = FakeAudioCapture(chunks=[generate_sine_pcm(200, audio_format=fmt)] * 5, chunk_delay_sec=0.05)
        ctrl = _make_controller(capture=slow_cap)
        self.assertTrue(ctrl.start_capture()["ok"])
        busy = ctrl.start_capture()
        self.assertFalse(busy["ok"])
        self.assertEqual(busy["error_code"], "SESSION_BUSY")
        ctrl.cancel("cleanup")

        # Missing explicit device -> DEVICE_UNAVAILABLE
        dm = AudioDeviceManager(device_provider=lambda: [AudioDevice("avfoundation:1", "Ext Mic", "input", is_default=True)])
        ctrl_dev = _make_controller(device_manager=dm)
        bad_dev = ctrl_dev.start_capture(device_id="avfoundation:99")
        self.assertFalse(bad_dev["ok"])
        self.assertEqual(bad_dev["error_code"], "DEVICE_UNAVAILABLE")

        # Unavailable STT -> STT_UNAVAILABLE
        class _DeadSTT(FakeSTTProvider):
            def is_available(self) -> bool:
                return False

        ctrl_stt = _make_controller(stt=_DeadSTT())
        bad_stt = ctrl_stt.start_capture()
        self.assertFalse(bad_stt["ok"])
        self.assertEqual(bad_stt["error_code"], "STT_UNAVAILABLE")

        # Invalid config -> CONFIG_INVALID
        bad_cfg = VoiceDesktopConfig()
        bad_cfg.audio.persist_raw_audio = True
        ctrl_cfg = _make_controller(config=bad_cfg)
        bad_res = ctrl_cfg.start_capture()
        self.assertFalse(bad_res["ok"])
        self.assertEqual(bad_res["error_code"], "CONFIG_INVALID")

    def test_emergency_stop_blocks_and_cancels_review_capture_and_tts(self) -> None:
        tts = FakeTTSProvider()
        ctrl = _make_controller(tts=tts)
        self.assertTrue(ctrl.start_capture()["ok"])
        self.assertEqual(ctrl.stop_capture_and_transcribe()["state"], "review")

        ctrl.set_emergency_stopped(True, reason="test_estop")
        self.assertTrue(ctrl.get_status()["emergency_stopped"])
        self.assertIsNone(ctrl.get_status()["pending_transcript"])
        self.assertEqual(ctrl.start_capture()["error_code"], "EMERGENCY_STOPPED")
        self.assertEqual(ctrl.consume_review()["error_code"], "EMERGENCY_STOPPED")
        self.assertEqual(ctrl.speak("hi")["error_code"], "EMERGENCY_STOPPED")

        ctrl.set_emergency_stopped(False)
        self.assertFalse(ctrl.get_status()["emergency_stopped"])
        self.assertEqual(ctrl.state, "idle")

    def test_tts_interruption_muted_and_mic_suspended_during_tts(self) -> None:
        tts = FakeTTSProvider(delay_sec=0.5)
        ctrl = _make_controller(tts=tts)

        result_holder: dict = {}

        def _speak_bg() -> None:
            result_holder["res"] = ctrl.speak("Long spoken reply for interruption test.")

        t = threading.Thread(target=_speak_bg, daemon=True)
        t.start()
        time.sleep(0.05)

        blocked = ctrl.start_capture()
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["error_code"], "MIC_SUSPENDED_DURING_TTS")

        ctrl.stop_speaking("user_clicked_stop")
        t.join(timeout=2.0)
        self.assertTrue(result_holder["res"]["cancelled"])
        self.assertEqual(result_holder["res"]["error_code"], "CANCELLED")
        self.assertGreaterEqual(tts.stop_count, 1)

        # Muted speak skips truthfully
        ctrl.set_muted(True)
        muted_res = ctrl.speak("Should not play")
        self.assertTrue(muted_res["ok"])
        self.assertTrue(muted_res["skipped"])
        self.assertEqual(muted_res["chars_spoken"], 0)

        # Unavailable TTS fails closed
        ctrl.set_muted(False)
        ctrl_no_tts = _make_controller(tts=FakeTTSProvider(available=False))
        err_tts = ctrl_no_tts.speak("Hello")
        self.assertFalse(err_tts["ok"])
        self.assertEqual(err_tts["error_code"], "TTS_UNAVAILABLE")

    def test_default_controller_uses_real_factories_not_fakes(self) -> None:
        ctrl = PushToTalkSessionController()
        self.assertNotIsInstance(ctrl.capture, FakeAudioCapture)
        self.assertNotIsInstance(ctrl.stt, FakeSTTProvider)
        self.assertNotIsInstance(ctrl.tts, FakeTTSProvider)
        st = ctrl.get_status()
        self.assertEqual(st["state"], "idle")
        self.assertFalse(st["microphone_active"])
        self.assertNotEqual(st["active_stt_backend"], "fake")
        self.assertNotEqual(st["active_tts_backend"], "fake")

    def test_missing_and_truncated_whisper_model_fail_before_capture(self) -> None:
        import os
        import tempfile
        from unittest.mock import patch
        from jarvis_voice_services.config import STTConfig
        from jarvis_voice_services.stt.whisper_cpp import WhisperCppProvider

        class _SpyCapture(FakeAudioCapture):
            def __init__(self) -> None:
                super().__init__(chunks=[generate_sine_pcm(200, amplitude=0.3)])
                self.called = False

            def capture(self, **kwargs):
                self.called = True
                return super().capture(**kwargs)

        # 1. Missing model
        spy_missing = _SpyCapture()
        missing_stt = WhisperCppProvider(STTConfig(model_id="base", model_path="/nonexistent/ggml-base.bin"))
        with patch.object(missing_stt, "is_available", return_value=True):
            ctrl_missing = _make_controller(capture=spy_missing, stt=missing_stt)
            status_missing = ctrl_missing.get_status()
            self.assertFalse(status_missing["stt_ready"])
            self.assertIsNotNone(status_missing["stt_error"])

            res_missing = ctrl_missing.start_capture()
            self.assertFalse(res_missing["ok"])
            self.assertEqual(res_missing["state"], "error")
            self.assertEqual(res_missing["error_code"], "MODEL_NOT_READY")
            self.assertFalse(spy_missing.called, "Microphone capture must not start when model is missing")

        # 2. Truncated / size-mismatch model
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_path = os.path.join(tmpdir, "ggml-base.bin")
            with open(bad_path, "wb") as fh:
                fh.write(b"truncated")

            spy_trunc = _SpyCapture()
            trunc_stt = WhisperCppProvider(STTConfig(model_id="base", model_path=bad_path))
            with patch.object(trunc_stt, "is_available", return_value=True):
                ctrl_trunc = _make_controller(capture=spy_trunc, stt=trunc_stt)
                status_trunc = ctrl_trunc.get_status()
                self.assertFalse(status_trunc["stt_ready"])
                self.assertIn("Unexpected size", status_trunc["stt_error"] or "")

                res_trunc = ctrl_trunc.start_capture()
                self.assertFalse(res_trunc["ok"])
                self.assertEqual(res_trunc["state"], "error")
                self.assertEqual(res_trunc["error_code"], "MODEL_NOT_READY")
                self.assertIn("Unexpected size", res_trunc["error_message"] or "")
                self.assertFalse(spy_trunc.called, "Microphone capture must not start when model is truncated")


if __name__ == "__main__":
    unittest.main()
