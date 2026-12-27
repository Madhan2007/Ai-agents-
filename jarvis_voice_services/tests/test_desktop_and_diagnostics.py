"""Unit tests for desktop services (tray, hotkeys, launcher, notifications, lifecycle, diagnostics)."""

from __future__ import annotations

import time
import unittest

from jarvis_voice_services.audio.devices import AudioDeviceManager
from jarvis_voice_services.config import VoiceDesktopConfig
from jarvis_voice_services.contracts import (
    AudioDevice,
    HardwareProfile,
    HotkeyBinding,
    LaunchRequest,
    NotificationRequest,
    PermissionState,
    PermissionStatus,
    VoiceSessionEvent,
    VoiceSessionState,
)
from jarvis_voice_services.desktop.hotkeys import GlobalHotkeyService, normalize_shortcut
from jarvis_voice_services.desktop.launcher import AllowlistedAppLauncher
from jarvis_voice_services.desktop.lifecycle import AppLifecycleManager, LifecycleState
from jarvis_voice_services.desktop.notifications import DesktopNotificationService, FakeNotificationService
from jarvis_voice_services.desktop.policy_client import JarvisPolicyBrokerClient, StrictFakePolicyBroker
from jarvis_voice_services.desktop.tray import SystemTrayService
from jarvis_voice_services.diagnostics.service import DiagnosticsService
from jarvis_voice_services.stt.fake import FakeSTTProvider
from jarvis_voice_services.tts.fake import FakeTTSProvider


class TestDesktopAndDiagnostics(unittest.TestCase):
    def test_tray_state_follows_voice_events_and_actions(self) -> None:
        tray = SystemTrayService()
        self.assertTrue(tray.start())
        seen_actions: list[str] = []
        tray.register_action("voice.stop", seen_actions.append)

        tray.on_voice_event(
            VoiceSessionEvent(
                session_id="s1",
                state=VoiceSessionState.LISTENING,
                previous_state=VoiceSessionState.IDLE,
                seq=1,
            )
        )
        state = tray.get_state()
        self.assertTrue(state.microphone_active)
        self.assertIn("Listening", state.tooltip)
        self.assertTrue(tray.trigger_action("voice.stop"))
        self.assertEqual(seen_actions, ["voice.stop"])
        self.assertFalse(tray.trigger_action("unknown.action"))
        tray.stop()
        self.assertFalse(tray.is_running)

    def test_hotkeys_normalization_conflict_and_policy_denial(self) -> None:
        self.assertEqual(normalize_shortcut("Shift+Cmd+Space"), "cmd+shift+space")
        broker = JarvisPolicyBrokerClient(max_tier="R1", audit_enabled=False)
        hk = GlobalHotkeyService(policy_broker=broker)
        triggered: list[str] = []

        ok, _ = hk.register(
            HotkeyBinding("ptt", "Cmd+Shift+Space", "push_to_talk.toggle"),
            callback=lambda b: triggered.append(b.action),
        )
        self.assertTrue(ok)
        # Conflict with different modifier order
        ok_conflict, msg = hk.register(HotkeyBinding("dup", "Shift+Cmd+Space", "other"))
        self.assertFalse(ok_conflict)
        self.assertIn("conflict", msg.lower())

        self.assertTrue(hk.trigger("shift+cmd+space"))
        self.assertEqual(triggered, ["push_to_talk.toggle"])
        self.assertTrue(hk.unregister("ptt"))
        self.assertFalse(hk.trigger("Cmd+Shift+Space"))

        # Broker denial prevents registration
        deny_hk = GlobalHotkeyService(policy_broker=StrictFakePolicyBroker(deny_all=True))
        ok_deny, _ = deny_hk.register(HotkeyBinding("ptt", "Cmd+Space", "push_to_talk.toggle"))
        self.assertFalse(ok_deny)

    def test_launcher_and_notifications_broker_enforcement(self) -> None:
        deny_broker = StrictFakePolicyBroker(deny_all=True)
        launcher = AllowlistedAppLauncher(deny_broker, process_runner=lambda _c: (True, 1, None))
        res_launch = launcher.launch(LaunchRequest(app_id="vscode"))
        self.assertFalse(res_launch.success)
        self.assertEqual(res_launch.outcome, "DENIED")

        notif = DesktopNotificationService(deny_broker)
        res_notif = notif.send(NotificationRequest(title="Hi", message="Test"))
        self.assertFalse(res_notif.success)
        self.assertEqual(res_notif.outcome, "DENIED")

        allow_broker = StrictFakePolicyBroker(allow_effects={"desktop.notify"})
        fake_notif = FakeNotificationService(allow_broker)
        res_ok = fake_notif.send(NotificationRequest(title="Ready", message="Voice initialized"))
        self.assertTrue(res_ok.success)
        self.assertEqual(len(fake_notif.sent), 1)

    def test_lifecycle_graceful_shutdown_lifo_and_timeout(self) -> None:
        order: list[str] = []
        lc = AppLifecycleManager(shutdown_timeout_sec=1.0)
        lc.register_startup("init", lambda: order.append("start"))
        lc.register_shutdown("first", lambda: order.append("stop_first"))
        lc.register_shutdown("second", lambda: order.append("stop_second"))
        ok, err = lc.start()
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertEqual(lc.state, LifecycleState.RUNNING)

        clean, errors = lc.shutdown(reason="test")
        self.assertTrue(clean)
        self.assertEqual(errors, [])
        self.assertEqual(lc.state, LifecycleState.STOPPED)
        self.assertEqual(order, ["start", "stop_second", "stop_first"])

        # Timeout handling
        lc_slow = AppLifecycleManager(shutdown_timeout_sec=0.1)
        lc_slow.register_shutdown("hung", lambda: time.sleep(0.5))
        lc_slow.start()
        clean_slow, slow_errors = lc_slow.shutdown(reason="timeout_test")
        self.assertFalse(clean_slow)
        self.assertTrue(any("timeout" in e.lower() for e in slow_errors))

    def test_diagnostics_snapshot_schema_for_ui_consumer(self) -> None:
        fake_hw = HardwareProfile(
            os_name="Darwin",
            os_version="macOS 27.0",
            machine_arch="arm64",
            cpu_model="Apple M1",
            cpu_cores=8,
            ram_total_mb=8192,
            ram_available_mb=3200,
            python_version="3.15.2",
            is_apple_silicon=True,
            gpu_summary="Metal",
            available_binaries={"whisper-cli": "/opt/homebrew/bin/whisper-cli", "ffmpeg": "/opt/homebrew/bin/ffmpeg", "say": "/usr/bin/say"},
        )
        fake_devs = [
            AudioDevice("avfoundation:1", "External Microphone", "input", is_default=True),
            AudioDevice("coreaudio:out:External Headphones", "External Headphones", "output", is_default=True),
        ]
        svc = DiagnosticsService(
            VoiceDesktopConfig(),
            device_manager=AudioDeviceManager(device_provider=lambda: fake_devs),
            stt_provider=FakeSTTProvider(),
            tts_provider=FakeTTSProvider(),
            tray_service=SystemTrayService(),
            hotkey_service=GlobalHotkeyService(),
            hardware_detector=lambda: fake_hw,
            permission_checker=lambda **_kw: PermissionStatus(
                permission="microphone", state=PermissionState.GRANTED, platform="macOS"
            ),
        )
        snap = svc.collect_snapshot()
        data = snap.to_dict()
        self.assertEqual(data["hardware"]["cpu_model"], "Apple M1")
        self.assertTrue(data["voice_availability"]["stt_available"])
        self.assertTrue(data["voice_availability"]["tts_available"])
        self.assertTrue(data["voice_availability"]["text_fallback_ready"])
        self.assertIn("camera", data["excluded_inputs"])
        self.assertIn("tanglish", svc.get_language_settings_summary()["readiness"])

    def test_diagnostics_prefers_physical_device_for_permission_probe(self) -> None:
        captured: dict = {}
        fake_devs = [
            AudioDevice("avfoundation:0", "Microsoft Teams Audio", "input", is_default=False, is_virtual=True),
            AudioDevice("avfoundation:1", "External Microphone", "input", is_default=True, is_virtual=False),
        ]

        def fake_perm(*, probe_backend=False, device_id=None):
            captured["probe_backend"] = probe_backend
            captured["device_id"] = device_id
            return PermissionStatus(permission="microphone", state=PermissionState.GRANTED, platform="macOS")

        svc = DiagnosticsService(
            VoiceDesktopConfig(),
            device_manager=AudioDeviceManager(device_provider=lambda: fake_devs),
            stt_provider=FakeSTTProvider(),
            tts_provider=FakeTTSProvider(),
            permission_checker=fake_perm,
        )
        snap = svc.collect_snapshot(probe_microphone=True)
        self.assertTrue(captured["probe_backend"])
        self.assertEqual(captured["device_id"], "avfoundation:1")
        self.assertEqual(snap.voice_availability.permission_state, PermissionState.GRANTED)


if __name__ == "__main__":
    unittest.main()
