# JARVIS Voice & Desktop Services — Integration Guide

Version: `1.0` (Release Readiness Baseline)  
Branch: `feature/voice-desktop-services`  
For: **Desktop UI Agent** (`feature/desktop-ui`) and **Backend Integration Agent** (`jarvis/`)

This package (`jarvis_voice_services`) is self-contained, local-only, and zero-paid-API. It never modifies `desktop/` or `jarvis/`.

---

## 1. Desktop UI Integration (`feature/desktop-ui`)

See also [VOICE_UI_CONTRACT.md](VOICE_UI_CONTRACT.md) for JSON event payloads.

### Recommended Wiring Pattern (Loopback Bridge or Tauri Sidecar)
1. **Diagnostics & Setup Wizard:**
   ```python
   from jarvis_voice_services.diagnostics.service import DiagnosticsService
   from jarvis_voice_services.audio.permissions import get_first_launch_permission_guidance
   from jarvis_voice_services.stt.integrity import check_all_models, check_runtime_dependencies

   diag = DiagnosticsService(config, stt_provider=stt, tts_provider=tts)
   snapshot = diag.collect_snapshot(probe_microphone=False).to_dict()
   guidance = get_first_launch_permission_guidance()
   deps = check_runtime_dependencies()
   models = [m.to_dict() for m in check_all_models(compute_hash=False)]
   ```
   - Call `probe_microphone=True` **only** on explicit user action ("Test microphone" / first push-to-talk).
   - Display `guidance["steps"]` and `guidance["privacy_guarantees"]` in the Setup Wizard.
   - Surface `snapshot["voice_availability"]["blockers"]` directly when degraded; **always keep typed input active**.

2. **Push-to-Talk Lifecycle:**
   - Subscribe UI state to `orchestrator.add_listener(callback)`.
   - Show an unmistakable active mic badge whenever `state == "LISTENING"`.
   - When `transcript.needs_review == True` (low confidence OR Tamil/Tanglish/auto-detected speech), **halt dispatch and render an editable transcript confirmation box**.
   - On **Emergency Stop** (`Ctrl/Cmd+Shift+X`), immediately call `orchestrator.cancel(reason="emergency_stop")`.

3. **System Tray:**
   - Subscribe tray rendering to `tray_service.add_listener(cb)` and route tray menu clicks to `tray_service.trigger_action(action)`.

---

## 2. Backend Integration (`jarvis/`)

Implement `CoreBackendProtocol` (already wrapped in `jarvis_voice_services/orchestrator/backend_adapter.py`):

```python
class CoreBackendProtocol(Protocol):
    async def process_request(self, request: CoreRequest) -> CoreResponse: ...
    def get_status(self) -> Dict[str, Any]: ...
```

### Mandatory Safety Invariants
1. **Policy Broker:** Every desktop side effect (`app.open`, `desktop.notify`, `hotkey.register`) passes through `PolicyBrokerProtocol.authorize_and_record(...)` and produces an `ActionReceipt`. Never bypass it.
2. **Voice is NOT authorization:** `request.source == "voice"` carries zero elevated authority for R2/R3 operations (file deletion, patch application, shell execution). Require explicit UI approval bound to exact action, target, arguments hash, and expiry.
3. **Graceful fallback:** If `JARVISOrchestratorG4` fails to initialize, `JarvisCoreBackendAdapter` automatically degrades to deterministic `jarvis.cli` matching (`TIME`, `STATUS`, `DELETE` denial, truthful `UNSUPPORTED`).
4. **No raw audio forwarding:** Only the reviewed text transcript is forwarded to `process_request`. Raw PCM bytes are cleared in memory immediately after transcription.

### Lifecycle & Graceful Shutdown
```python
from jarvis_voice_services.desktop.lifecycle import AppLifecycleManager

lifecycle = AppLifecycleManager(shutdown_timeout_sec=5.0)
lifecycle.register_shutdown("voice_orchestrator", lambda: orchestrator.cancel("app_shutdown"))
lifecycle.register_shutdown("tts_stop", tts.stop)
lifecycle.install_signal_handlers()
lifecycle.start()
```
Hooks execute in **LIFO order** within `shutdown_timeout_sec`.
