"""Unit tests for audio device selection, VAD, capture recovery, and playback."""

from __future__ import annotations

import threading
import unittest

from jarvis_voice_services.audio.capture import FakeAudioCapture, FFmpegAudioCapture
from jarvis_voice_services.audio.devices import AudioDeviceManager, select_device
from jarvis_voice_services.audio.playback import FakeAudioPlayback
from jarvis_voice_services.audio.vad import (
    EnergyVAD,
    apply_noise_gate,
    compute_pcm_rms,
    generate_silence_pcm,
    generate_sine_pcm,
    pcm_to_wav_bytes,
)
from jarvis_voice_services.config import AudioConfig, VADConfig
from jarvis_voice_services.contracts import AudioChunk, AudioDevice, AudioFormat


class TestAudioModule(unittest.TestCase):
    def test_device_selection_missing_unsupported_and_virtual(self) -> None:
        # Missing devices
        dev, err = select_device([], kind="input")
        self.assertIsNone(dev)
        self.assertIn("No input audio devices", err or "")

        devices = [
            AudioDevice("v1", "Microsoft Teams Audio", "input", is_default=True, is_virtual=True),
            AudioDevice("p1", "MacBook Pro Microphone", "input", is_default=False, is_virtual=False),
            AudioDevice("o1", "External Headphones", "output", is_default=True, is_virtual=False),
        ]
        # Prefers physical over virtual default
        dev, err = select_device(devices, kind="input", prefer_physical=True)
        self.assertIsNone(err)
        self.assertEqual(dev.device_id if dev else None, "p1")

        # Explicit unsupported device returns error (never silently substitutes)
        dev, err = select_device(devices, kind="input", requested_id="nonexistent:99")
        self.assertIsNone(dev)
        self.assertIn("not found", err or "")

        # AudioDeviceManager resolves input/output cleanly
        mgr = AudioDeviceManager(device_provider=lambda: devices)
        self.assertEqual(len(mgr.list_inputs()), 2)
        self.assertEqual(len(mgr.list_outputs()), 1)

    def test_vad_detects_speech_silence_and_pre_speech_timeout(self) -> None:
        fmt = AudioFormat(sample_rate_hz=16000, channels=1, sample_width_bytes=2)
        vad = EnergyVAD(
            VADConfig(
                enabled=True,
                energy_threshold=0.02,
                noise_floor_multiplier=2.0,
                min_speech_ms=200,
                silence_duration_ms=400,
                pre_speech_timeout_sec=1.0,
                noise_calibration_ms=100,
            )
        )
        quiet = generate_silence_pcm(100, fmt)
        tone = generate_sine_pcm(100, frequency_hz=440.0, amplitude=0.35, audio_format=fmt)

        # Calibrate quiet noise floor
        floor = vad.calibrate_noise_floor(quiet)
        self.assertGreater(floor, 0.0)

        # Feed speech then silence -> should endpoint on silence
        for _ in range(3):
            d = vad.analyze(AudioChunk(data=tone, audio_format=fmt, duration_ms=100.0))
            self.assertTrue(d.is_speech)
        self.assertTrue(vad.speech_detected)

        stopped = None
        for _ in range(5):
            d = vad.analyze(AudioChunk(data=quiet, audio_format=fmt, duration_ms=100.0))
            if d.should_stop:
                stopped = d.stop_reason
                break
        self.assertEqual(stopped, "silence")

        # Pure silence -> pre-speech timeout
        vad.reset()
        stop_reason = None
        for _ in range(15):
            d = vad.analyze(AudioChunk(data=quiet, audio_format=fmt, duration_ms=100.0))
            if d.should_stop:
                stop_reason = d.stop_reason
                break
        self.assertEqual(stop_reason, "no_speech_timeout")

    def test_noise_gate_and_wav_wrapping(self) -> None:
        fmt = AudioFormat()
        quiet = generate_sine_pcm(100, amplitude=0.002, audio_format=fmt)
        loud = generate_sine_pcm(100, amplitude=0.4, audio_format=fmt)
        gated_quiet = apply_noise_gate(quiet, threshold_rms=0.02)
        self.assertEqual(compute_pcm_rms(gated_quiet), 0.0)
        gated_loud = apply_noise_gate(loud, threshold_rms=0.02)
        self.assertGreater(compute_pcm_rms(gated_loud), 0.1)

        wav = pcm_to_wav_bytes(loud, fmt)
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertIn(b"WAVE", wav[:16])

    def test_capture_timeout_cancellation_and_missing_device(self) -> None:
        fmt = AudioFormat()
        tone = generate_sine_pcm(200, amplitude=0.3, audio_format=fmt)
        cap = FakeAudioCapture(chunks=[tone] * 20, audio_format=fmt)

        # Timeout bound
        res_timeout = cap.capture(max_duration_sec=0.5)
        self.assertTrue(res_timeout.success)
        self.assertEqual(res_timeout.stopped_reason, "timeout")
        self.assertTrue(res_timeout.speech_detected)

        # Cancellation before completion
        stop_ev = threading.Event()
        stop_ev.set()
        res_cancel = cap.capture(stop_event=stop_ev)
        self.assertFalse(res_cancel.success)
        self.assertEqual(res_cancel.stopped_reason, "cancelled")
        self.assertEqual(res_cancel.pcm_bytes, b"")

        # Manual stop_event mid-capture retains already-collected PCM for STT
        slow_cap = FakeAudioCapture(chunks=[tone] * 6, audio_format=fmt, chunk_delay_sec=0.03)
        manual_stop = threading.Event()
        threading.Timer(0.05, manual_stop.set).start()
        res_manual = slow_cap.capture(stop_event=manual_stop)
        self.assertTrue(res_manual.success)
        self.assertEqual(res_manual.stopped_reason, "manual")
        self.assertTrue(len(res_manual.pcm_bytes) > 0)
        self.assertTrue(res_manual.speech_detected)

        # Explicit cancel() mid-capture discards already-collected PCM
        cancel_cap = FakeAudioCapture(chunks=[tone] * 6, audio_format=fmt, chunk_delay_sec=0.03)
        threading.Timer(0.05, cancel_cap.cancel).start()
        res_explicit_cancel = cancel_cap.capture()
        self.assertFalse(res_explicit_cancel.success)
        self.assertEqual(res_explicit_cancel.stopped_reason, "cancelled")
        self.assertEqual(res_explicit_cancel.pcm_bytes, b"")

        # Missing microphone on FFmpegAudioCapture
        empty_mgr = AudioDeviceManager(device_provider=lambda: [])
        ff = FFmpegAudioCapture(config=AudioConfig(), device_manager=empty_mgr)
        res_missing = ff.capture(device_id="missing")
        self.assertFalse(res_missing.success)
        self.assertIn(res_missing.error_code, {"DEVICE_UNAVAILABLE", "FFMPEG_MISSING"})

    def test_playback_fake_cancel_and_failure(self) -> None:
        pb = FakeAudioPlayback(play_delay_sec=0.5)
        stop_ev = threading.Event()
        threading.Timer(0.05, stop_ev.set).start()
        ok, err = pb.play_file("dummy.aiff", stop_event=stop_ev)
        self.assertFalse(ok)
        self.assertEqual(err, "cancelled")

        pb_fail = FakeAudioPlayback(should_fail=True)
        ok, err = pb_fail.play_file("dummy.aiff")
        self.assertFalse(ok)
        self.assertIsNotNone(err)


if __name__ == "__main__":
    unittest.main()
