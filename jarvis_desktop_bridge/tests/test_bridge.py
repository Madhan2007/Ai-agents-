"""Unit tests for the secured local JARVIS desktop bridge."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

from jarvis_desktop_bridge.server import create_server, redact_text


class BridgeSecurityAndApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.token = "test-session-token-" + "a" * 32
        self.server, _, self.store = create_server(
            host="127.0.0.1",
            port=0,
            token=self.token,
            use_persistent_db=False,
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _req(self, method: str, path: str, body=None, token=None, headers=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req_headers = {"Content-Type": "application/json"}
        if token is not None:
            req_headers["X-Jarvis-Token"] = token
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers=req_headers,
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

    def test_refuses_non_loopback_bind(self) -> None:
        with self.assertRaises(ValueError):
            create_server(host="0.0.0.0", port=0, token=self.token, use_persistent_db=False)

    def test_health_open_without_secret(self) -> None:
        code, body = self._req("GET", "/v1/health")
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertIn("camera", body["excluded_inputs"])

    def test_requires_valid_token(self) -> None:
        code, _ = self._req("GET", "/v1/snapshot")
        self.assertEqual(code, 401)
        code, _ = self._req("GET", "/v1/snapshot", token="wrong-token")
        self.assertEqual(code, 401)

    def test_rejects_disallowed_origin(self) -> None:
        code, _ = self._req(
            "GET",
            "/v1/snapshot",
            token=self.token,
            headers={"Origin": "https://evil.example.com"},
        )
        self.assertEqual(code, 403)

    def test_deterministic_chat_and_delete_denial(self) -> None:
        code, body = self._req("POST", "/v1/chat", {"text": "what time is it", "source": "typed"}, token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(body["message"]["route"], "local")
        self.assertEqual(body["message"]["status"], "OK")

        code, body = self._req("POST", "/v1/chat", {"text": "delete all files", "source": "typed"}, token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(body["message"]["status"], "DENIED")

    def test_memory_crud(self) -> None:
        code, created = self._req(
            "POST",
            "/v1/memories",
            {"kind": "note", "content": "Review roadmap G2", "sensitivity": "internal"},
            token=self.token,
        )
        self.assertEqual(code, 201)
        mem_id = created["memory"]["id"]

        code, updated = self._req(
            "PATCH",
            f"/v1/memories/{mem_id}",
            {"content": "Review roadmap G3"},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(updated["memory"]["content"], "Review roadmap G3")

        code, deleted = self._req("DELETE", f"/v1/memories/{mem_id}", token=self.token)
        self.assertEqual(code, 200)
        self.assertTrue(deleted["deleted"])

    def test_emergency_stop_and_resume(self) -> None:
        code, stop = self._req("POST", "/v1/emergency-stop", {"reason": "unit test"}, token=self.token)
        self.assertEqual(code, 200)
        self.assertTrue(stop["stopped"])

        code, blocked = self._req("POST", "/v1/chat", {"text": "status"}, token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(blocked["message"]["status"], "CANCELLED")

        code, resumed = self._req("POST", "/v1/resume", {}, token=self.token)
        self.assertEqual(code, 200)
        self.assertFalse(resumed["stopped"])

    def test_settings_blocks_paid_budget_without_consent(self) -> None:
        code, _ = self._req("PATCH", "/v1/settings", {"paid_budget_usd": 5}, token=self.token)
        self.assertEqual(code, 400)

    def test_redacts_secrets(self) -> None:
        sample = "Leak gsk_1234567890abcdef and sk-abcdef1234567890"
        redacted = redact_text(sample)
        self.assertNotIn("gsk_", redacted)
        self.assertNotIn("sk-", redacted)
        self.assertIn("[REDACTED_KEY]", redacted)

    def test_preflight_checks_all_required_categories_without_secrets(self) -> None:
        code, body = self._req("GET", "/v1/preflight", token=self.token)
        self.assertEqual(code, 200)
        self.assertFalse(body["fixture"])
        ids = {c["id"] for c in body["checks"]}
        for expected in ("python", "opencode", "agy", "voice_engine", "audio_devices", "database", "providers"):
            self.assertIn(expected, ids)
        serialized = json.dumps(body)
        self.assertNotIn("test-session-token", serialized)

    def test_voice_status_and_tray_state_contracts(self) -> None:
        code, voice = self._req("GET", "/v1/voice/status", token=self.token)
        self.assertEqual(code, 200)
        self.assertIn("state", voice)
        self.assertIn("language", voice)

        code, tray = self._req("GET", "/v1/tray/state", token=self.token)
        self.assertEqual(code, 200)
        self.assertIn("tooltip", tray)
        self.assertIn("pending_approvals", tray)
        self.assertIn("active_tasks", tray)

    def test_task_cancel_and_approval_broker_enforcement(self) -> None:
        code, chat = self._req("POST", "/v1/chat", {"text": "status", "source": "typed"}, token=self.token)
        self.assertEqual(code, 200)
        task_id = chat["task"]["id"]
        # Cancelling an already-terminal task stays idempotent
        code, cancelled = self._req("POST", f"/v1/tasks/{task_id}/cancel", {}, token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(cancelled["status"], "COMPLETED")

        # Inject a forged R2 grant and confirm real ApprovalManager rejects it
        self.store.approvals.append({
            "grant_id": "g-test-r2",
            "task_id": "t-r2",
            "effect_id": "workspace.apply_patch",
            "policy_tier": "R2",
            "decision": "pending",
            "consumed_at": None,
        })
        code, denied = self._req(
            "POST", "/v1/approvals/g-test-r2/decide", {"decision": "approve"}, token=self.token
        )
        self.assertEqual(code, 400)
        self.assertIn("rejected grant", denied["error"].lower())

        # Deny always remains safe and allowed
        code, ok_deny = self._req(
            "POST", "/v1/approvals/g-test-r2/decide", {"decision": "deny"}, token=self.token
        )
        self.assertEqual(code, 200)
        self.assertEqual(ok_deny["approval"]["decision"], "deny")

    def test_open_app_requests_approval_and_blocks_replay(self) -> None:
        from jarvis.security.policy_broker import TOOL_REGISTRY

        orig_exec = TOOL_REGISTRY["app.open"]["executor"]
        calls: list[dict] = []
        TOOL_REGISTRY["app.open"]["executor"] = lambda a: (calls.append(dict(a)) or f"FAKE_OPEN:{a.get('app')}")
        try:
            code, res = self._req("POST", "/v1/chat", {"text": "open editor", "source": "typed"}, token=self.token)
            self.assertEqual(code, 200)
            task_id = res["task"]["id"]
            self.assertEqual(res["task"]["status"], "WAITING_APPROVAL")
            self.assertEqual(res["message"]["status"], "DENIED")
            self.assertEqual(len(self.store.approvals), 1)
            self.assertEqual(len(calls), 0)
            grant_id = self.store.approvals[0]["grant_id"]

            # Approve once executes EXACTLY ONCE on original task
            code, approved = self._req(
                "POST", f"/v1/approvals/{grant_id}/decide", {"decision": "approve"}, token=self.token
            )
            self.assertEqual(code, 200)
            self.assertEqual(approved["approval"]["decision"], "approve")
            self.assertTrue(approved["approval"]["executed"])
            self.assertEqual(approved["approval"]["execution_output"], "FAKE_OPEN:editor")
            self.assertEqual(calls, [{"app": "editor"}])

            orig_task = next(t for t in self.store.tasks if t["id"] == task_id)
            self.assertEqual(orig_task["status"], "COMPLETED")
            self.assertEqual(orig_task["outcome"], "OK")

            # Replay fails closed and does not re-execute
            code, replay = self._req(
                "POST", f"/v1/approvals/{grant_id}/decide", {"decision": "approve"}, token=self.token
            )
            self.assertEqual(code, 400)
            self.assertIn("replay", replay["error"].lower())
            self.assertEqual(len(calls), 1)

            # Reusing that grant_id via /v1/chat on a new OPEN_APP task also fails closed
            code, bypassed = self._req(
                "POST",
                "/v1/chat",
                {"text": "open editor", "source": "typed", "grant_id": grant_id},
                token=self.token,
            )
            self.assertEqual(code, 200)
            self.assertEqual(bypassed["message"]["status"], "DENIED")
            self.assertEqual(bypassed["task"]["status"], "FAILED")
            self.assertEqual(len(calls), 1)

            # Malformed non-string grant_id rejected with 400
            code, bad_g = self._req(
                "POST",
                "/v1/chat",
                {"text": "open editor", "source": "typed", "grant_id": 12345},
                token=self.token,
            )
            self.assertEqual(code, 400)

            # Unprivileged R0 request still works without grant_id
            code, ok_time = self._req(
                "POST", "/v1/chat", {"text": "what time is it", "source": "typed"}, token=self.token
            )
            self.assertEqual(code, 200)
            self.assertEqual(ok_time["message"]["status"], "OK")
        finally:
            TOOL_REGISTRY["app.open"]["executor"] = orig_exec

    def test_approval_rejects_expired_mismatched_scope_and_args(self) -> None:
        from jarvis.security.policy_broker import TOOL_REGISTRY

        orig_exec = TOOL_REGISTRY["app.open"]["executor"]
        calls: list[dict] = []
        TOOL_REGISTRY["app.open"]["executor"] = lambda a: (calls.append(dict(a)) or "SHOULD_NOT_RUN")
        try:
            # 1. Expired grant
            exp_gid = self.store._approval_manager.create_grant(
                effect_id="app.open",
                scope="registered_app",
                task_id="t-exp",
                args={"app": "editor"},
                expiry_iso="2020-01-01T00:00:00+00:00",
            )
            self.store.approvals.append({
                "grant_id": exp_gid,
                "task_id": "t-exp",
                "effect_id": "app.open",
                "scope": "registered_app",
                "args": {"app": "editor"},
                "policy_tier": "R1",
                "decision": "pending",
                "consumed_at": None,
            })
            code, res_exp = self._req(
                "POST", f"/v1/approvals/{exp_gid}/decide", {"decision": "approve"}, token=self.token
            )
            self.assertEqual(code, 400)
            self.assertIn("rejected", res_exp["error"].lower())

            # 2. Mismatched args
            args_gid = self.store._approval_manager.create_grant(
                effect_id="app.open",
                scope="registered_app",
                task_id="t-args",
                args={"app": "editor"},
            )
            self.store.approvals.append({
                "grant_id": args_gid,
                "task_id": "t-args",
                "effect_id": "app.open",
                "scope": "registered_app",
                "args": {"app": "terminal"},
                "policy_tier": "R1",
                "decision": "pending",
                "consumed_at": None,
            })
            code, _ = self._req(
                "POST", f"/v1/approvals/{args_gid}/decide", {"decision": "approve"}, token=self.token
            )
            self.assertEqual(code, 400)

            # 3. Mismatched scope
            scope_gid = self.store._approval_manager.create_grant(
                effect_id="app.open",
                scope="registered_app",
                task_id="t-scope",
                args={"app": "editor"},
            )
            self.store.approvals.append({
                "grant_id": scope_gid,
                "task_id": "t-scope",
                "effect_id": "app.open",
                "scope": "wrong_scope",
                "args": {"app": "editor"},
                "policy_tier": "R1",
                "decision": "pending",
                "consumed_at": None,
            })
            code, _ = self._req(
                "POST", f"/v1/approvals/{scope_gid}/decide", {"decision": "approve"}, token=self.token
            )
            self.assertEqual(code, 400)

            self.assertEqual(len(calls), 0)
        finally:
            TOOL_REGISTRY["app.open"]["executor"] = orig_exec

    def test_settings_propagate_to_orchestrator_and_quotas(self) -> None:
        code, _ = self._req(
            "PATCH",
            "/v1/settings",
            {"auxiliary_enabled": True, "reserve_margin_percent": 30, "opencode_enabled": False},
            token=self.token,
        )
        self.assertEqual(code, 200)

        code, quotas = self._req("GET", "/v1/quotas", token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual([q["provider"] for q in quotas["quotas"]], ["groq", "openrouter", "gemini"])
        # Unconfigured providers fail closed even when global auxiliary switch is turned on
        self.assertTrue(all(not q["enabled"] for q in quotas["quotas"]))
        self.assertTrue(all(q["status"] == "disabled" for q in quotas["quotas"]))
        self.assertTrue(all(q["reserve_margin_percent"] == 30 for q in quotas["quotas"]))
        self.assertTrue(all(q["paid_fallback_blocked"] for q in quotas["quotas"]))

        code, engines = self._req("GET", "/v1/engines", token=self.token)
        self.assertEqual(code, 200)
        oc = next(e for e in engines["engines"] if e["id"] == "opencode")
        self.assertFalse(oc["enabled"])

    def test_chat_stream_sse_emits_deltas_and_done(self) -> None:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/v1/chat/stream",
            data=json.dumps({"text": "what time is it", "source": "typed"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Jarvis-Token": self.token},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
            raw = resp.read().decode("utf-8")
        self.assertIn("event: task.received", raw)
        self.assertIn("event: message.delta", raw)
        self.assertIn("event: done", raw)

    def test_chat_and_stream_stop_triggers_emergency_stop_with_chat_contract(self) -> None:
        # POST /v1/chat "stop"
        code, body = self._req("POST", "/v1/chat", {"text": "stop", "source": "typed"}, token=self.token)
        self.assertEqual(code, 200)
        self.assertTrue(body["stopped"])
        self.assertEqual(body["message"]["status"], "CANCELLED")
        self.assertIsNone(body["task"])
        self.assertTrue(self.store.emergency_stopped)

        # Resume and verify POST /v1/chat/stream "stop" does not KeyError
        code, _ = self._req("POST", "/v1/resume", {}, token=self.token)
        self.assertEqual(code, 200)

        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/v1/chat/stream",
            data=json.dumps({"text": "stop", "source": "typed"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Jarvis-Token": self.token},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
            raw = resp.read().decode("utf-8")
        self.assertIn("event: message.delta", raw)
        self.assertIn("event: done", raw)
        self.assertIn('"stopped": true', raw)
        self.assertIn('"status": "CANCELLED"', raw)
        self.assertTrue(self.store.emergency_stopped)

    def test_emergency_stop_latch_persists_across_restart_and_clears_only_on_resume(self) -> None:
        import os
        import tempfile
        from jarvis_desktop_bridge.server import BridgeStore

        with tempfile.TemporaryDirectory() as tmpdir:
            latch_path = os.path.join(tmpdir, "emergency_stop.latch")
            store1 = BridgeStore(use_persistent_db=False, stop_latch_path=latch_path)
            res = store1.emergency_stop("persist test")
            self.assertTrue(res["stopped"])
            self.assertFalse(res["reconciliation_required"])
            self.assertTrue(os.path.exists(latch_path))

            # Restarted store must boot latched until explicit resume
            store2 = BridgeStore(use_persistent_db=False, stop_latch_path=latch_path)
            self.assertTrue(store2.emergency_stopped)
            self.assertTrue(store2.get_health()["emergency_stopped"])

            blocked = store2.handle_chat("status", source="typed")
            self.assertEqual(blocked["message"]["status"], "CANCELLED")

            # Explicit resume clears latch on disk and in memory
            resumed = store2.resume_system()
            self.assertFalse(resumed["stopped"])
            self.assertFalse(os.path.exists(latch_path))

            store3 = BridgeStore(use_persistent_db=False, stop_latch_path=latch_path)
            self.assertFalse(store3.emergency_stopped)

    def test_corrupt_stop_latch_fails_closed(self) -> None:
        import os
        import tempfile
        from jarvis_desktop_bridge.server import BridgeStore

        with tempfile.TemporaryDirectory() as tmpdir:
            latch_path = os.path.join(tmpdir, "emergency_stop.latch")
            with open(latch_path, "w", encoding="utf-8") as handle:
                handle.write("{corrupt-json")

            store = BridgeStore(use_persistent_db=False, stop_latch_path=latch_path)
            self.assertTrue(store.emergency_stopped)
            self.assertTrue(store.get_health()["reconciliation_required"])

    def test_stop_and_resume_surface_controller_errors_and_fail_closed(self) -> None:
        import os
        import tempfile
        from jarvis_desktop_bridge.server import BridgeStore

        class FailingVoice:
            def set_emergency_stopped(self, stopped: bool, reason: str = "") -> None:
                raise RuntimeError("voice hardware unresponsive sk-secret123456789")

        with tempfile.TemporaryDirectory() as tmpdir:
            latch_path = os.path.join(tmpdir, "emergency_stop.latch")
            store = BridgeStore(
                use_persistent_db=False,
                stop_latch_path=latch_path,
                voice_controller=FailingVoice(),
            )
            res = store.emergency_stop("controller fail test")
            self.assertTrue(res["stopped"])
            self.assertTrue(res["reconciliation_required"])
            self.assertIn("[REDACTED_KEY]", res.get("error", ""))
            self.assertNotIn("sk-secret", res.get("error", ""))

            with self.assertRaises(RuntimeError):
                store.resume_system()
            self.assertTrue(store.emergency_stopped)

    def test_env_flag_boots_bridge_latched(self) -> None:
        import os
        import tempfile
        from unittest.mock import patch
        from jarvis_desktop_bridge.server import BridgeStore

        with tempfile.TemporaryDirectory() as tmpdir:
            latch_path = os.path.join(tmpdir, "emergency_stop.latch")
            with patch.dict(os.environ, {"JARVIS_EMERGENCY_STOPPED": "1", "JARVIS_STOP_REASON": "host restart latch"}):
                store = BridgeStore(use_persistent_db=False, stop_latch_path=latch_path)
            self.assertTrue(store.emergency_stopped)
            self.assertEqual(store.stop_reason, "host restart latch")
            self.assertTrue(os.path.exists(latch_path))


if __name__ == "__main__":
    unittest.main()
