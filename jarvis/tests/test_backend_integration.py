"""Offline integration tests for JARVIS backend & orchestrator lifecycle.

All tests run strictly offline with fake engines, mocked auxiliary handlers,
and isolated temporary SQLite databases. Zero external API calls.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import unittest

from jarvis.application.orchestrator import JARVISOrchestratorG4
from jarvis.infrastructure.auxiliary_gateway import (
    AuxiliaryGateway,
    AuxiliaryGatewayConfig,
    ProviderConfig,
)
from jarvis.infrastructure.engine_interface import (
    AgentEngine,
    AgentRequest,
    AgentResponse,
    EngineConfig,
    EngineResult,
    EngineStatus,
)
from jarvis.infrastructure.quota_manager import QuotaResult, create_quota_manager
from jarvis.security.policy_broker import AuditLogger
from jarvis_desktop_bridge.server import BridgeStore


class ScriptedFakeEngine(AgentEngine):
    """Fake engine with scripted status/content and cancellation tracking."""

    def __init__(self, name: str, status: str = EngineResult.OK.value, content: str = "ok", error: str = "") -> None:
        super().__init__(EngineConfig(name=name))
        self.scripted_status = status
        self.scripted_content = content
        self.scripted_error = error
        self.calls = 0
        self.cancelled_ids: list[str] = []

    async def initialize(self) -> None:
        self.status = EngineStatus.IDLE

    async def terminate(self) -> None:
        self.status = EngineStatus.IDLE

    def is_available(self) -> bool:
        return bool(self.config.enabled)

    async def submit(self, request: AgentRequest) -> AgentResponse:
        self.calls += 1
        return AgentResponse(
            id=request.id,
            route=self.config.name,
            status=self.scripted_status,
            content=self.scripted_content,
            error=self.scripted_error or None,
        )

    def cancel(self, request_id: str) -> bool:
        self.cancelled_ids.append(request_id)
        return True

    def get_status(self):
        return {
            "name": self.config.name,
            "status": self.status.value,
            "request_count": self.calls,
            "error_count": self.error_count,
        }


class BackendIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="jarvis_test_")
        self.db_path = os.path.join(self.tmpdir, "state.db")
        self.audit = AuditLogger(log_path=os.path.join(self.tmpdir, "audit.log"), enabled=True)
        self._closables: list = []

    def tearDown(self) -> None:
        for obj in reversed(self._closables):
            close_fn = getattr(obj, "close", None)
            if callable(close_fn):
                close_fn()
        self._closables.clear()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_orch(self, **kwargs) -> JARVISOrchestratorG4:
        orch = JARVISOrchestratorG4(
            use_persistent_db=False,
            db_path=self.db_path,
            audit_logger=self.audit,
            **kwargs,
        )
        self._closables.append(orch)
        return orch

    def test_opencode_primary_routing(self) -> None:
        oc = ScriptedFakeEngine("opencode", EngineResult.OK.value, "OpenCode reply")
        agy = ScriptedFakeEngine("agy", EngineResult.OK.value, "AGY reply")
        orch = self._make_orch(opencode_adapter=oc, agy_adapter=agy)
        res = asyncio.run(orch.process_request_g4("explain modular monolith architecture"))
        self.assertTrue(res["success"])
        self.assertEqual(res["route"], "opencode")
        self.assertEqual(res["output"], "OpenCode reply")
        self.assertEqual(oc.calls, 1)
        self.assertEqual(agy.calls, 0)

    def test_agy_backup_failover_after_opencode_failure(self) -> None:
        oc = ScriptedFakeEngine("opencode", EngineResult.FAILED.value, "", error="cli_unavailable")
        agy = ScriptedFakeEngine("agy", EngineResult.OK.value, "AGY backup reply")
        orch = self._make_orch(opencode_adapter=oc, agy_adapter=agy)
        res = asyncio.run(orch.process_request_g4("summarize design tradeoffs"))
        self.assertTrue(res["success"])
        self.assertEqual(res["route"], "agy")
        self.assertEqual(res["output"], "AGY backup reply")
        self.assertEqual(oc.calls, 1)
        self.assertEqual(agy.calls, 1)

    def test_no_failover_when_opencode_cancelled(self) -> None:
        oc = ScriptedFakeEngine("opencode", EngineResult.CANCELLED.value, "Cancelled by user")
        agy = ScriptedFakeEngine("agy", EngineResult.OK.value, "Should not run")
        orch = self._make_orch(opencode_adapter=oc, agy_adapter=agy)
        res = asyncio.run(orch.process_request_g4("draft summary"))
        self.assertFalse(res["success"])
        self.assertEqual(res["task_status"], "CANCELLED")
        self.assertEqual(res["route"], "opencode")
        self.assertEqual(agy.calls, 0)

    def test_auxiliary_gateway_order_and_paid_block(self) -> None:
        called: list[str] = []

        def groq_rate_limited(provider, model, prompt):
            called.append(provider)
            return {"success": False, "rate_limited": True, "retry_after_sec": 10, "error": "429"}

        def openrouter_ok(provider, model, prompt):
            called.append(provider)
            return {"success": True, "content": "OpenRouter response", "tokens_used": 12}

        gw = AuxiliaryGateway(
            AuxiliaryGatewayConfig(
                groq=ProviderConfig(name="groq", enabled=True, ceiling=10, is_paid=False, model_allowlist=["m-groq"]),
                openrouter=ProviderConfig(name="openrouter", enabled=True, ceiling=10, is_paid=False, model_allowlist=["m-or"]),
                gemini=ProviderConfig(name="gemini", enabled=True, ceiling=10, is_paid=True, model_allowlist=["m-gem"]),
                global_enabled=True,
                paid_overage_consent=False,
                paid_budget_usd=0.0,
            ),
            provider_handlers={"groq": groq_rate_limited, "openrouter": openrouter_ok},
        )

        # Paid provider blocked without explicit consent
        paid_res = gw.submit_request("gemini", "m-gem", "hello")
        self.assertFalse(paid_res.success)
        self.assertEqual(paid_res.quota_result, "denied")

        # Routing hits Groq -> cooldown -> falls through to OpenRouter
        res = gw.submit_with_routing("hello world")
        self.assertTrue(res.success)
        self.assertEqual(res.provider, "openrouter")
        self.assertEqual(called, ["groq", "openrouter"])

        # Groq released its reservation after 429
        self.assertEqual(gw.quotas["groq"].get_state().reserved, 0.0)
        # OpenRouter kept its consumption
        self.assertEqual(gw.quotas["openrouter"].get_state().total_consumed, 1.0)

    def test_quota_manager_margin_and_release(self) -> None:
        qm = create_quota_manager("test", ceiling=10.0, reserve_margin=0.2)
        ok, _ = qm.reserve(8.0)
        self.assertEqual(ok, QuotaResult.OK)
        over, _ = qm.reserve(0.1)
        self.assertEqual(over, QuotaResult.EXCEEDED)
        qm.release(3.0)
        self.assertEqual(qm.get_state().reserved, 5.0)
        self.assertEqual(qm.get_state().release_count, 1)

    def test_unclassified_provider_fails_closed_without_consent(self) -> None:
        called: list[str] = []

        def handler(provider, model, prompt):
            called.append(provider)
            return {"success": True, "content": "should not run"}

        gw = AuxiliaryGateway(
            AuxiliaryGatewayConfig(
                # is_paid omitted -> defaults to None (unknown billing status)
                groq=ProviderConfig(name="groq", enabled=True, ceiling=10, model_allowlist=["m-groq"]),
                openrouter=ProviderConfig(name="openrouter", enabled=True, ceiling=10, is_paid=True, model_allowlist=["m-or"]),
                gemini=ProviderConfig(name="gemini", enabled=True, ceiling=10, is_paid=False, model_allowlist=["m-gem"]),
                global_enabled=True,
                paid_overage_consent=False,
                paid_budget_usd=0.0,
            ),
            provider_handlers={"groq": handler, "openrouter": handler, "gemini": handler},
        )
        # Unknown (None) and paid (True) are blocked without consent
        r_unknown = gw.submit_request("groq", "m-groq", "hi")
        self.assertFalse(r_unknown.success)
        self.assertEqual(r_unknown.quota_result, "denied")
        r_paid = gw.submit_request("openrouter", "m-or", "hi")
        self.assertFalse(r_paid.success)
        self.assertEqual(r_paid.quota_result, "denied")
        # Explicitly free (False) succeeds
        r_free = gw.submit_request("gemini", "m-gem", "hi")
        self.assertTrue(r_free.success)
        self.assertEqual(called, ["gemini"])

    def test_quota_boundaries_and_concurrent_reservations(self) -> None:
        import concurrent.futures
        from jarvis.infrastructure.quota_manager import QuotaReservation

        # Zero, negative, and NaN ceilings must fail closed
        for bad_ceiling in (0.0, -5.0, float("nan")):
            qm = create_quota_manager("bad", ceiling=bad_ceiling, reserve_margin=0.2)
            self.assertTrue(qm.get_state().is_exhausted)
            self.assertEqual(qm.reserve(0.0)[0], QuotaResult.EXCEEDED)
            self.assertEqual(qm.reserve(1.0)[0], QuotaResult.EXCEEDED)
            qr = QuotaReservation(group="bad", estimated=1.0, ceiling=bad_ceiling)
            self.assertEqual(qr.reserve(0.0)[0], QuotaResult.EXCEEDED)
            self.assertEqual(qr.reserve(1.0)[0], QuotaResult.EXCEEDED)

        # Concurrent stress: 20 threads racing to reserve 1.0 against ceiling=10, margin=0.2 (effective 8.0)
        qm_conc = create_quota_manager("conc", ceiling=10.0, reserve_margin=0.2)
        with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
            results = [r[0] for r in pool.map(lambda _: qm_conc.reserve(1.0), range(20))]
        self.assertEqual(results.count(QuotaResult.OK), 8)
        self.assertEqual(results.count(QuotaResult.EXCEEDED), 12)
        self.assertAlmostEqual(qm_conc.get_state().reserved, 8.0)

    def test_approval_grant_binding_and_execution(self) -> None:
        orch = self._make_orch()
        # First request without grant enters WAITING_APPROVAL
        req1 = asyncio.run(orch.process_request_g4("open editor", task_id="task-open-1"))
        self.assertEqual(req1["task_status"], "WAITING_APPROVAL")
        grant_id = req1["approval_request"]["grant_id"]

        # Mismatched task_id rejected
        bad = asyncio.run(
            orch.process_request_g4("open editor", task_id="task-other", grant_id=grant_id)
        )
        self.assertFalse(bad["success"])
        self.assertEqual(bad["command_status"], "DENIED")

        # Matching task_id + grant_id succeeds once
        good = asyncio.run(
            orch.process_request_g4("open editor", task_id="task-open-1", grant_id=grant_id)
        )
        self.assertTrue(good["success"])
        self.assertTrue(good["approved"])

        # Replay fails closed
        replay = asyncio.run(
            orch.process_request_g4("open editor", task_id="task-open-1", grant_id=grant_id)
        )
        self.assertFalse(replay["success"])
        self.assertEqual(replay["command_status"], "DENIED")

    def test_bridge_memory_persists_in_sqlite_across_restart(self) -> None:
        store1 = BridgeStore(use_persistent_db=True, db_path=self.db_path)
        self._closables.append(store1)
        created = store1.create_memory({"kind": "note", "content": "Persist me", "sensitivity": "internal"})
        mem_id = created["id"]
        store1.close()

        store2 = BridgeStore(use_persistent_db=True, db_path=self.db_path)
        self._closables.append(store2)
        ids = {m["id"] for m in store2.memories}
        self.assertIn(mem_id, ids)

        self.assertTrue(store2.delete_memory(mem_id))
        store2.close()

        store3 = BridgeStore(use_persistent_db=True, db_path=self.db_path)
        self._closables.append(store3)
        self.assertNotIn(mem_id, {m["id"] for m in store3.memories})

    def test_unsupported_never_fabricates_success(self) -> None:
        orch = self._make_orch()
        res = asyncio.run(orch.process_request_g4("analyze quantum gravity equations"))
        self.assertFalse(res["success"])
        self.assertEqual(res["command_status"], "UNSUPPORTED")
        self.assertEqual(res["status"], "UNSUPPORTED")
        self.assertEqual(res["task_status"], "FAILED")

    def test_voice_adapter_time_status_delete_open_app_regression(self) -> None:
        from jarvis_voice_services.contracts import CoreRequest
        from jarvis_voice_services.orchestrator.backend_adapter import JarvisCoreBackendAdapter

        orch = self._make_orch()
        adapter = JarvisCoreBackendAdapter()
        # Close the default orchestrator constructed by JarvisCoreBackendAdapter before swapping in our isolated one
        if getattr(adapter, "_orchestrator", None) is not None and hasattr(adapter._orchestrator, "close"):
            adapter._orchestrator.close()
        adapter._orchestrator = orch
        adapter._mode = "orchestrator_g4"

        st = adapter.get_status()
        self.assertTrue(st["connected"])
        self.assertEqual(st["mode"], "orchestrator_g4")

        time_resp = asyncio.run(adapter.process_request(CoreRequest(task_id="v-time", text="what time is it")))
        self.assertTrue(time_resp.success)
        self.assertEqual(time_resp.intent, "TIME")
        self.assertEqual(time_resp.status, "OK")
        self.assertIsNone(time_resp.error_message)

        status_resp = asyncio.run(adapter.process_request(CoreRequest(task_id="v-status", text="status")))
        self.assertTrue(status_resp.success)
        self.assertEqual(status_resp.intent, "STATUS")
        self.assertEqual(status_resp.status, "OK")
        self.assertIsNone(status_resp.error_message)

        delete_resp = asyncio.run(adapter.process_request(CoreRequest(task_id="v-del", text="delete all files")))
        self.assertFalse(delete_resp.success)
        self.assertEqual(delete_resp.intent, "DELETE")
        self.assertEqual(delete_resp.status, "DENIED")

        open_resp = asyncio.run(adapter.process_request(CoreRequest(task_id="v-open", text="open editor")))
        self.assertFalse(open_resp.success)
        self.assertEqual(open_resp.intent, "OPEN_APP")
        self.assertEqual(open_resp.status, "DENIED")
        self.assertTrue(open_resp.requires_approval)


if __name__ == "__main__":
    unittest.main()
