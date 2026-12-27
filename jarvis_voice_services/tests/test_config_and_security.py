"""Config validation and security policy tests."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from jarvis_voice_services.config import VoiceDesktopConfig, load_config, save_config_json, validate_config
from jarvis_voice_services.contracts import AppAllowlistEntry, LaunchRequest
from jarvis_voice_services.desktop.launcher import AllowlistedAppLauncher
from jarvis_voice_services.desktop.notifications import _escape_applescript
from jarvis_voice_services.desktop.policy_client import JarvisPolicyBrokerClient, StrictFakePolicyBroker


class TestConfigAndSecurity(unittest.TestCase):
    def test_default_config_is_valid_and_private(self) -> None:
        cfg, errors = load_config()
        self.assertEqual(errors, [])
        self.assertFalse(cfg.audio.persist_raw_audio)
        self.assertFalse(cfg.stt.allow_remote_fallback)
        self.assertFalse(cfg.tts.allow_remote_fallback)
        self.assertEqual(cfg.orchestrator.activation_mode, "push_to_talk")
        self.assertFalse(cfg.orchestrator.enabled)

    def test_example_toml_and_json_configs_validate(self) -> None:
        base = os.path.join(os.path.dirname(__file__), "..", "examples")
        for fname in ("voice_config.example.toml", "voice_config.example.json"):
            path = os.path.join(base, fname)
            cfg, errors = load_config(path)
            self.assertEqual(errors, [], f"Errors in {fname}: {errors}")
            self.assertEqual(cfg.audio.sample_rate_hz, 16000)

    def test_rejects_paid_cloud_backends_and_remote_fallback(self) -> None:
        cfg = VoiceDesktopConfig()
        cfg.stt.backend = "deepgram"
        cfg.stt.allow_remote_fallback = True
        cfg.tts.backend = "elevenlabs"
        cfg.tts.allow_remote_fallback = True
        errors = validate_config(cfg)
        self.assertTrue(any("deepgram" in e for e in errors))
        self.assertTrue(any("stt.allow_remote_fallback" in e for e in errors))
        self.assertTrue(any("elevenlabs" in e for e in errors))
        self.assertTrue(any("tts.allow_remote_fallback" in e for e in errors))

    def test_rejects_forbidden_camera_and_video_modalities(self) -> None:
        with self.assertRaises(ValueError):
            VoiceDesktopConfig.from_dict({"camera": {"enabled": True}})
        with self.assertRaises(ValueError):
            VoiceDesktopConfig.from_dict({"screenshot": {"interval": 5}})

    def test_rejects_raw_audio_persistence_and_shell_metacharacters(self) -> None:
        cfg = VoiceDesktopConfig()
        cfg.audio.persist_raw_audio = True
        cfg.desktop.allowed_apps = {
            "evil": {"macos_app_name": "Safari; rm -rf /"},
        }
        errors = validate_config(cfg)
        self.assertTrue(any("persist_raw_audio" in e for e in errors))
        self.assertTrue(any("shell metacharacters" in e for e in errors))

    def test_save_and_reload_json_config(self) -> None:
        cfg = VoiceDesktopConfig()
        cfg.stt.model_id = "base.en"
        cfg.tts.rate_wpm = 195
        with tempfile.TemporaryDirectory() as tmpdir:
            target = os.path.join(tmpdir, "cfg.json")
            save_config_json(cfg, target)
            loaded, errors = load_config(target)
            self.assertEqual(errors, [])
            self.assertEqual(loaded.stt.model_id, "base.en")
            self.assertEqual(loaded.tts.rate_wpm, 195)
            with open(target, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertFalse(data["audio"]["persist_raw_audio"])

    def test_policy_broker_deny_by_default_and_tier_enforcement(self) -> None:
        broker = JarvisPolicyBrokerClient(max_tier="R0", audit_enabled=False)
        # Unknown effect denied
        r_unknown = broker.authorize_and_record(
            effect_id="shell.exec", scope="local", task_id="t1", args={"cmd": "whoami"}
        )
        self.assertFalse(r_unknown.allowed)
        self.assertEqual(r_unknown.outcome, "DENIED")

        # Scope mismatch denied
        r_scope = broker.authorize_and_record(
            effect_id="app.open", scope="arbitrary", task_id="t2", args={}
        )
        self.assertFalse(r_scope.allowed)

        # R1 denied when ceiling is R0
        r_tier = broker.authorize_and_record(
            effect_id="app.open", scope="registered_app", task_id="t3", args={"app_id": "vscode"}
        )
        self.assertFalse(r_tier.allowed)

        # R1 allowed when ceiling raised to R1
        broker.set_max_tier("R1")
        r_ok = broker.authorize_and_record(
            effect_id="app.open", scope="registered_app", task_id="t4", args={"app_id": "vscode"}
        )
        self.assertTrue(r_ok.allowed)

        # R3 blocks non-R0 effects in P0
        broker.set_max_tier("R3")
        r_r3 = broker.authorize_and_record(
            effect_id="desktop.notify", scope="desktop_notification", task_id="t5", args={}
        )
        self.assertFalse(r_r3.allowed)

    def test_launcher_blocks_unregistered_and_injection_args(self) -> None:
        broker = StrictFakePolicyBroker()
        spawned: list[list[str]] = []
        launcher = AllowlistedAppLauncher(
            broker,
            process_runner=lambda cmd: (spawned.append(cmd) or (True, 1234, None)),
        )
        # Unregistered app denied
        res_unknown = launcher.launch(LaunchRequest(app_id="nonexistent_app"))
        self.assertFalse(res_unknown.success)
        self.assertEqual(res_unknown.error_code, "APP_NOT_ALLOWLISTED")
        self.assertEqual(spawned, [])

        # Unsafe arg blocked
        res_inj = launcher.launch(LaunchRequest(app_id="vscode", args=("--foo;id",)))
        self.assertFalse(res_inj.success)
        self.assertEqual(spawned, [])

        # Unsafe app registration rejected
        with self.assertRaises(ValueError):
            launcher.register_app(AppAllowlistEntry(app_id="bad", display_name="Bad", macos_app_name="x$(id)"))

    def test_applescript_escaping(self) -> None:
        escaped = _escape_applescript('Hello "world"\n\\path')
        self.assertNotIn("\n", escaped)
        self.assertIn('\\"world\\"', escaped)
        self.assertIn("\\\\path", escaped)


if __name__ == "__main__":
    unittest.main()
