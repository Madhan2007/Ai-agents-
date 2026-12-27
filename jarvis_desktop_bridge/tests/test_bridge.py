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

        # Inject a pending R2 grant and confirm approval refuses without real ApprovalManager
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
        self.assertIn("refusing to approve", denied["error"].lower())

        # Deny always remains safe and allowed
        code, ok_deny = self._req(
            "POST", "/v1/approvals/g-test-r2/decide", {"decision": "deny"}, token=self.token
        )
        self.assertEqual(code, 200)
        self.assertEqual(ok_deny["approval"]["decision"], "deny")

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


if __name__ == "__main__":
    unittest.main()
