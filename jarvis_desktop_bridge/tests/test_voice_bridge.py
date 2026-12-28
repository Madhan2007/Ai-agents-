"""Offline HTTP bridge regression tests for PushToTalkSessionController wiring.

Uses FakeAudioCapture, FakeSTTProvider, and FakeTTSProvider injected directly
into PushToTalkSessionController — never opens microphone, speaker, or network.
"""

from __future__ import annotations

import json
import threading
import time
import unittest
import urllib.error
import urllib.request

from jarvis_desktop_bridge.server import create_server
from jarvis_voice_services.audio.capture import FakeAudioCapture
from jarvis_voice_services.audio.vad import generate_sine_pcm
from jarvis_voice_services.config import VoiceDesktopConfig
from jarvis_voice_services.orchestrator.session_controller import PushToTalkSessionController
from jarvis_voice_services.stt.fake import FakeSTTProvider
from jarvis_voice_services.tts.fake import FakeTTSProvider


def _make_fake_controller(
    *,
    stt_text: str = "what time is it",
    stt_available: bool = True,
    tts_available: bool = True,
    tts_delay_sec: float = 0.0,
) -> tuple[PushToTalkSessionController, FakeTTSProvider]:
    cfg = VoiceDesktopConfig()
    cfg.orchestrator.feedback_cooldown_ms = 0

    class _ToggleSTT(FakeSTTProvider):
        def is_available(self) -> bool:
            return stt_available

    tts = FakeTTSProvider(available=tts_available, delay_sec=tts_delay_sec)
    ctrl = PushToTalkSessionController(
        config=cfg,
        capture=FakeAudioCapture(chunks=[generate_sine_pcm(300, amplitude=0.3)]),
        stt=_ToggleSTT(fixed_text=stt_text, confidence=0.92),
        tts=tts,
    )
    return ctrl, tts


class VoiceBridgeIntegrationTests(unittest.TestCase):
    def _start_bridge(self, voice_controller=None):
        token = "voice-bridge-test-token-" + "b" * 32
        server, _, store = create_server(
            host="127.0.0.1",
            port=0,
            token=token,
            use_persistent_db=False,
            voice_controller=voice_controller,
        )
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def _cleanup():
            store.close()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

        self.addCleanup(_cleanup)
        return port, token, store

    def _req(self, port: int, token: str, method: str, path: str, body=None, use_token: bool = True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if use_token:
            headers["X-Jarvis-Token"] = token
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            try:
                return err.code, json.loads(err.read().decode("utf-8"))
            finally:
                err.close()

    def test_requires_token_and_fails_closed_without_voice_worker(self) -> None:
        port, token, _ = self._start_bridge(voice_controller=None)
        code, _ = self._req(port, token, "POST", "/v1/voice/start", {}, use_token=False)
        self.assertEqual(code, 401)

        code, body = self._req(port, token, "POST", "/v1/voice/start", {})
        self.assertEqual(code, 503)
        self.assertEqual(body["error_code"], "VOICE_WORKER_UNAVAILABLE")

        code, diag = self._req(port, token, "GET", "/v1/voice/diagnostics")
        self.assertEqual(code, 503)
        self.assertEqual(diag["error_code"], "VOICE_WORKER_UNAVAILABLE")

    def test_rejects_raw_audio_remote_urls_and_out_of_bounds_inputs(self) -> None:
        ctrl, _ = _make_fake_controller()
        port, token, _ = self._start_bridge(voice_controller=ctrl)

        code, err = self._req(port, token, "POST", "/v1/voice/start", {"raw_audio": "abc"})
        self.assertEqual(code, 400)
        self.assertIn("not permitted", err["error"].lower())

        code, err = self._req(port, token, "POST", "/v1/voice/start", {"audio_url": "https://evil.example/a.wav"})
        self.assertEqual(code, 400)
        self.assertIn("not permitted", err["error"].lower())

        code, err = self._req(port, token, "POST", "/v1/voice/start", {"max_duration_sec": 999})
        self.assertEqual(code, 400)

        code, err = self._req(port, token, "POST", "/v1/voice/speak", {"text": "hi", "volume": 2.5})
        self.assertEqual(code, 400)

    def test_full_ptt_review_edit_core_dispatch_and_optional_tts(self) -> None:
        ctrl, tts = _make_fake_controller(stt_text="what time is it")
        port, token, store = self._start_bridge(voice_controller=ctrl)

        # Initial status never opens mic
        code, st0 = self._req(port, token, "GET", "/v1/voice/status")
        self.assertEqual(code, 200)
        self.assertEqual(st0["state"], "idle")
        self.assertFalse(st0["microphone_active"])
        self.assertTrue(st0["voice_worker_connected"])

        # Explicit start -> listening
        code, started = self._req(port, token, "POST", "/v1/voice/start", {"language": "en", "max_duration_sec": 10})
        self.assertEqual(code, 200)
        self.assertEqual(started["state"], "listening")

        # Tray mirrors live microphone_active
        code, tray = self._req(port, token, "GET", "/v1/tray/state")
        self.assertEqual(code, 200)
        self.assertTrue(tray["microphone_active"])
        self.assertEqual(tray["voice_state"], "listening")

        # Stop & transcribe halts at review — NEVER auto-dispatches to Core
        code, stopped = self._req(port, token, "POST", "/v1/voice/stop", {"timeout_sec": 5})
        self.assertEqual(code, 200)
        self.assertEqual(stopped["state"], "review")
        self.assertTrue(stopped["review_required"])
        self.assertEqual(stopped["transcript"]["text"], "what time is it")
        self.assertNotIn("pcm_bytes", stopped.get("capture", {}))
        self.assertEqual(len(store.tasks), 0)

        # Confirm edited transcript -> dispatches to real orchestrator with source="voice"
        code, reviewed = self._req(
            port,
            token,
            "POST",
            "/v1/voice/review",
            {"accepted": True, "edited_text": "status", "speak_reply": True},
        )
        self.assertEqual(code, 200)
        self.assertTrue(reviewed["accepted"])
        self.assertTrue(reviewed["edited"])
        self.assertEqual(reviewed["chat"]["task"]["source"], "voice")
        self.assertEqual(reviewed["chat"]["message"]["status"], "OK")
        self.assertEqual(len(tts.spoken_requests), 1)
        self.assertEqual(reviewed["state"], "idle")

    def test_voice_never_bypasses_approval_gating_or_r3_denial(self) -> None:
        ctrl, _ = _make_fake_controller(stt_text="delete all files")
        port, token, store = self._start_bridge(voice_controller=ctrl)

        self._req(port, token, "POST", "/v1/voice/start", {})
        self._req(port, token, "POST", "/v1/voice/stop", {})
        code, del_res = self._req(port, token, "POST", "/v1/voice/review", {"accepted": True})
        self.assertEqual(code, 200)
        self.assertEqual(del_res["chat"]["message"]["status"], "DENIED")
        self.assertEqual(del_res["chat"]["task"]["policy_tier"], "R3")

        # open editor still requires approval
        self._req(port, token, "POST", "/v1/voice/start", {})
        self._req(port, token, "POST", "/v1/voice/stop", {})
        code, open_res = self._req(
            port,
            token,
            "POST",
            "/v1/voice/review",
            {"accepted": True, "edited_text": "open editor"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(open_res["chat"]["task"]["status"], "WAITING_APPROVAL")
        self.assertEqual(len(store.approvals), 1)

    def test_estop_resume_mute_and_tts_interruption(self) -> None:
        ctrl, tts = _make_fake_controller(tts_delay_sec=0.4)
        port, token, _ = self._start_bridge(voice_controller=ctrl)

        # Pending review cleared on E-stop
        self._req(port, token, "POST", "/v1/voice/start", {})
        self._req(port, token, "POST", "/v1/voice/stop", {})
        code, _ = self._req(port, token, "POST", "/v1/emergency-stop", {"reason": "test_estop"})
        self.assertEqual(code, 200)

        code, blocked_start = self._req(port, token, "POST", "/v1/voice/start", {})
        self.assertEqual(code, 409)
        self.assertEqual(blocked_start["error_code"], "EMERGENCY_STOPPED")

        code, _ = self._req(port, token, "POST", "/v1/resume", {})
        self.assertEqual(code, 200)

        # Mute propagates to controller
        code, _ = self._req(port, token, "PATCH", "/v1/settings", {"voice_muted": True})
        self.assertEqual(code, 200)
        code, muted_speak = self._req(port, token, "POST", "/v1/voice/speak", {"text": "muted test"})
        self.assertEqual(code, 200)
        self.assertTrue(muted_speak["skipped"])

        # Interrupt active TTS
        self._req(port, token, "PATCH", "/v1/settings", {"voice_muted": False})
        holder: dict = {}

        def _speak_bg():
            holder["result"] = self._req(port, token, "POST", "/v1/voice/speak", {"text": "long playback"})

        t = threading.Thread(target=_speak_bg, daemon=True)
        t.start()
        time.sleep(0.05)
        code, _ = self._req(port, token, "POST", "/v1/voice/speak/stop", {"reason": "user_interrupt"})
        self.assertEqual(code, 200)
        t.join(timeout=2.0)
        self.assertEqual(holder["result"][0], 409)
        self.assertEqual(holder["result"][1]["error_code"], "CANCELLED")
        self.assertGreaterEqual(tts.stop_count, 1)

    def test_visible_failure_when_stt_or_tts_unavailable(self) -> None:
        ctrl_no_stt, _ = _make_fake_controller(stt_available=False)
        port1, token1, _ = self._start_bridge(voice_controller=ctrl_no_stt)
        code, res = self._req(port1, token1, "POST", "/v1/voice/start", {})
        self.assertEqual(code, 503)
        self.assertEqual(res["error_code"], "STT_UNAVAILABLE")

        ctrl_no_tts, _ = _make_fake_controller(tts_available=False)
        port2, token2, _ = self._start_bridge(voice_controller=ctrl_no_tts)
        code, res2 = self._req(port2, token2, "POST", "/v1/voice/speak", {"text": "hello"})
        self.assertEqual(code, 503)
        self.assertEqual(res2["error_code"], "TTS_UNAVAILABLE")

    def test_voice_init_failure_is_visible_and_fails_closed(self) -> None:
        import os
        import shutil
        import tempfile
        from unittest.mock import patch

        tmpdir = tempfile.mkdtemp(prefix="jarvis_vinit_")
        self.addCleanup(lambda: shutil.rmtree(tmpdir, ignore_errors=True))
        db_path = os.path.join(tmpdir, "state.db")

        with patch(
            "jarvis_desktop_bridge.server.PushToTalkSessionController",
            side_effect=RuntimeError("mic subsystem failed sk-1234567890abcdef"),
        ):
            token = "voice-init-err-" + "c" * 32
            server, _, store = create_server(
                host="127.0.0.1",
                port=0,
                token=token,
                use_persistent_db=True,
                db_path=db_path,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def _cleanup():
                store.close()
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

            self.addCleanup(_cleanup)

            code, health = self._req(port, token, "GET", "/v1/health", use_token=False)
            self.assertEqual(code, 200)
            self.assertFalse(health["voice_worker_connected"])
            self.assertIn("[REDACTED_KEY]", health["voice_init_error"])

            code, st = self._req(port, token, "GET", "/v1/voice/status")
            self.assertEqual(code, 200)
            self.assertEqual(st["state"], "error")
            self.assertEqual(st["error_code"], "VOICE_INIT_FAILED")
            self.assertFalse(st["voice_worker_connected"])
            self.assertIn("[REDACTED_KEY]", st["error_message"])

            code, start_res = self._req(port, token, "POST", "/v1/voice/start", {})
            self.assertEqual(code, 503)
            self.assertEqual(start_res["error_code"], "VOICE_INIT_FAILED")

            self.assertTrue(any(l["event"] == "voice.init_failed" for l in store.logs))

    def test_no_audio_and_cancel_clear_review(self) -> None:
        from jarvis_voice_services.audio.vad import generate_silence_pcm

        cfg = VoiceDesktopConfig()
        cfg.orchestrator.feedback_cooldown_ms = 0
        ctrl_silent = PushToTalkSessionController(
            config=cfg,
            capture=FakeAudioCapture(chunks=[generate_silence_pcm(300)]),
            stt=FakeSTTProvider(fixed_text="should not transcribe"),
            tts=FakeTTSProvider(),
        )
        port, token, store = self._start_bridge(voice_controller=ctrl_silent)

        self._req(port, token, "POST", "/v1/voice/start", {})
        code, stop_res = self._req(port, token, "POST", "/v1/voice/stop", {})
        self.assertEqual(code, 200)
        self.assertEqual(stop_res["state"], "idle")
        self.assertEqual(stop_res["error_code"], "NO_SPEECH")
        self.assertFalse(stop_res["review_required"])
        self.assertEqual(len(store.tasks), 0)

        # Cancel while idle/review cleanly resets
        ctrl2, _ = _make_fake_controller(stt_text="hello")
        port2, token2, _ = self._start_bridge(voice_controller=ctrl2)
        self._req(port2, token2, "POST", "/v1/voice/start", {})
        self._req(port2, token2, "POST", "/v1/voice/stop", {})
        code, cancelled = self._req(port2, token2, "POST", "/v1/voice/cancel", {"reason": "user_abort", "clear_review": True})
        self.assertEqual(code, 200)
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertIsNone(cancelled["pending_transcript"])


if __name__ == "__main__":
    unittest.main()
