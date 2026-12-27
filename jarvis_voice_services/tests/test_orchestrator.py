"""Unit & integration tests for the VoicePipelineOrchestrator and state machine."""

from __future__ import annotations

import asyncio
import threading
import unittest

from jarvis_voice_services.audio.capture import FakeAudioCapture
from jarvis_voice_services.audio.vad import generate_sine_pcm
from jarvis_voice_services.config import VoiceDesktopConfig
from jarvis_voice_services.contracts import AudioFormat, VoiceSessionEvent, VoiceSessionState
from jarvis_voice_services.orchestrator.backend_adapter import FakeCoreBackend
from jarvis_voice_services.orchestrator.pipeline import VoicePipelineOrchestrator
from jarvis_voice_services.orchestrator.state_machine import InvalidTransitionError, VoiceStateMachine
from jarvis_voice_services.stt.fake import FakeSTTProvider
from jarvis_voice_services.tts.fake import FakeTTSProvider


class TestVoiceOrchestrator(unittest.TestCase):
    def test_state_machine_transitions_and_guards(self) -> None:
        sm = VoiceStateMachine(session_id="test-sm")
        self.assertEqual(sm.state, VoiceSessionState.IDLE)
        with self.assertRaises(InvalidTransitionError):
            sm.transition(VoiceSessionState.TRANSCRIBING)  # illegal jump

        ev = sm.transition(VoiceSessionState.LISTENING, reason="ptt")
        self.assertEqual(ev.previous_state, VoiceSessionState.IDLE)
        self.assertEqual(ev.state, VoiceSessionState.LISTENING)
        self.assertEqual(ev.seq, 1)

        sm.transition(VoiceSessionState.TRANSCRIBING)
        sm.transition(VoiceSessionState.PROCESSING)
        sm.transition(VoiceSessionState.SPEAKING)
        sm.transition(VoiceSessionState.IDLE)
        self.assertEqual(sm.state, VoiceSessionState.IDLE)
        self.assertEqual(len(sm.get_history()), 5)

    def test_full_voice_turn_end_to_end_with_fakes(self) -> None:
        fmt = AudioFormat()
        pcm = generate_sine_pcm(400, amplitude=0.3, audio_format=fmt)
        cfg = VoiceDesktopConfig()
        cfg.orchestrator.feedback_cooldown_ms = 0

        events: list[VoiceSessionEvent] = []
        tts = FakeTTSProvider()
        orch = VoicePipelineOrchestrator(
            config=cfg,
            capture=FakeAudioCapture(chunks=[pcm], audio_format=fmt),
            stt=FakeSTTProvider(fixed_text="what time is it", confidence=0.95),
            tts=tts,
            backend=FakeCoreBackend(),
        )
        orch.add_listener(events.append)

        result = asyncio.run(orch.run_voice_turn())
        self.assertTrue(result.success)
        self.assertEqual(result.final_state, VoiceSessionState.IDLE)
        self.assertEqual(result.transcript.text if result.transcript else None, "what time is it")
        self.assertTrue(result.core_response and result.core_response.success)
        self.assertEqual(len(tts.spoken_requests), 1)

        # Verify state sequence
        states = [e.state for e in events]
        self.assertEqual(
            states,
            [
                VoiceSessionState.LISTENING,
                VoiceSessionState.TRANSCRIBING,
                VoiceSessionState.PROCESSING,
                VoiceSessionState.SPEAKING,
                VoiceSessionState.IDLE,
            ],
        )
        # Privacy check: serialized turn result contains NO raw pcm_bytes
        as_dict = result.to_dict()
        self.assertNotIn("pcm_bytes", as_dict.get("capture", {}))

    def test_overlapping_voice_sessions_are_prevented(self) -> None:
        fmt = AudioFormat()
        pcm = generate_sine_pcm(200, amplitude=0.3, audio_format=fmt)
        cfg = VoiceDesktopConfig()
        cfg.orchestrator.feedback_cooldown_ms = 0
        orch = VoicePipelineOrchestrator(
            config=cfg,
            capture=FakeAudioCapture(chunks=[pcm], audio_format=fmt, chunk_delay_sec=0.15),
            stt=FakeSTTProvider(fixed_text="status"),
            tts=FakeTTSProvider(),
            backend=FakeCoreBackend(),
        )

        async def _run_both():
            t1 = asyncio.create_task(orch.run_voice_turn())
            await asyncio.sleep(0.03)
            r2 = await orch.run_voice_turn()
            r1 = await t1
            return r1, r2

        r1, r2 = asyncio.run(_run_both())
        self.assertTrue(r1.success)
        self.assertFalse(r2.success)
        self.assertEqual(r2.error_code, "SESSION_BUSY")

    def test_cancel_during_tts_interrupts_playback(self) -> None:
        fmt = AudioFormat()
        pcm = generate_sine_pcm(200, amplitude=0.3, audio_format=fmt)
        cfg = VoiceDesktopConfig()
        cfg.orchestrator.feedback_cooldown_ms = 0
        tts = FakeTTSProvider(delay_sec=0.6)
        orch = VoicePipelineOrchestrator(
            config=cfg,
            capture=FakeAudioCapture(chunks=[pcm], audio_format=fmt),
            stt=FakeSTTProvider(fixed_text="status"),
            tts=tts,
            backend=FakeCoreBackend(),
        )
        threading.Timer(0.08, orch.cancel).start()
        result = asyncio.run(orch.run_voice_turn())
        self.assertTrue(result.cancelled)
        self.assertEqual(result.final_state, VoiceSessionState.CANCELLED)
        self.assertGreaterEqual(tts.stop_count, 1)

    def test_transcript_review_rejection_and_model_failure_and_typed_fallback(self) -> None:
        fmt = AudioFormat()
        pcm = generate_sine_pcm(200, amplitude=0.3, audio_format=fmt)
        cfg = VoiceDesktopConfig()
        cfg.orchestrator.require_transcript_review = True
        cfg.orchestrator.feedback_cooldown_ms = 0

        backend = FakeCoreBackend()
        orch = VoicePipelineOrchestrator(
            config=cfg,
            capture=FakeAudioCapture(chunks=[pcm], audio_format=fmt),
            stt=FakeSTTProvider(fixed_text="open terminal", confidence=0.8),
            tts=FakeTTSProvider(),
            backend=backend,
            transcript_reviewer=lambda _t: (False, ""),
        )
        res = asyncio.run(orch.run_voice_turn())
        self.assertTrue(res.success)
        self.assertFalse(res.review_accepted)
        self.assertEqual(len(backend.received_requests), 0)

        # Model load failure -> ERROR state, then typed fallback still succeeds
        orch_bad = VoicePipelineOrchestrator(
            config=VoiceDesktopConfig(),
            capture=FakeAudioCapture(chunks=[pcm], audio_format=fmt),
            stt=FakeSTTProvider(fail_load=True),
            tts=FakeTTSProvider(available=False),
            backend=FakeCoreBackend(),
        )
        res_err = asyncio.run(orch_bad.run_voice_turn())
        self.assertFalse(res_err.success)
        self.assertEqual(res_err.final_state, VoiceSessionState.ERROR)
        self.assertEqual(res_err.error_code, "MODEL_LOAD_FAILED")

        res_typed = asyncio.run(orch_bad.run_text_turn("what time is it"))
        self.assertTrue(res_typed.success)
        self.assertEqual(res_typed.final_state, VoiceSessionState.IDLE)


if __name__ == "__main__":
    unittest.main()
