# Source Map & Line-by-Line Walkthrough (`integration/jarvis-mvp`)

> **Status:** Desktop files reflect the working tree verified by Agent 2 on **2026-12-28**. Backend, bridge, and voice files marked **`[CHANGING]`** are actively being edited by other agents—re-verify exact line numbers before final submission.

---

## 1. Repository Module Map

| Area | Path | Purpose | Status |
|---|---|---|---|
| Desktop React shell | `desktop/src/` | 11 views + Emergency Stop modal, typed contracts, loopback HTTP/SSE client, opt-in fixtures | Desktop integration complete; layout polish files may be `[CHANGING]` |
| Desktop Tauri v2 host | `desktop/src-tauri/src/lib.rs` | Least-privilege native host (`core:default` only); spawns/stops local Python bridge with ephemeral token | `[VERIFIED - OFFLINE]` |
| Desktop tests | `desktop/src/test/` | Vitest + Testing Library unit/integration tests (18 tests) | `[VERIFIED - OFFLINE]` |
| Local loopback bridge | `jarvis_desktop_bridge/` | `127.0.0.1` HTTP/SSE server, token/Host/Origin validation, preflight checks | `[CHANGING]` |
| Core backend | `jarvis/` | CLI, domain models, SQLite persistence, policy broker, orchestrator, adapters, quota manager | `[CHANGING]` |
| Local voice services | `jarvis_voice_services/` | Audio devices, capture, VAD, `whisper.cpp` / `faster-whisper`, TTS, diagnostics | `[CHANGING]` |

---

## 2. Line-by-Line Walkthrough — Desktop Core Files

### A. `desktop/src/App.tsx` (56 lines)
- **Lines 1–16:** Imports `AppShell`, all 11 view components (`ActiveTaskView`, `ChatView`, `EnginesView`, `LogsView`, `MemoryView`, `PermissionsView`, `QuotaView`, `SettingsView`, `TaskHistoryView`, `VoiceView`, `WizardView`), `EmergencyStopModal`, `JarvisProvider`, `useJarvis`, and the `JarvisBridgeClient` type.
- **Lines 18–43 (`ActiveViewRouter`):** Reads `activeView` from `useJarvis()` and renders the matching view via a typed `switch` statement (no URL router needed for a single-window desktop shell).
- **Lines 45–54 (`App`):** Wraps the shell, active view, and global `EmergencyStopModal` inside `<JarvisProvider initialClient={initialClient}>`. In production, `initialClient` is omitted so the app defaults to the real local backend; unit tests explicitly inject `new FixtureBridgeClient(0)`.
- **Line 56:** Default export for `main.tsx`.

### B. `desktop/src/bridge/httpClient.ts` (214 lines)
- **Lines 1–19:** Imports shared TypeScript contract types from `../types/jarvis`.
- **Lines 21–30 (`isAllowedLoopbackUrl`):** Regex guard (`/^http:\/\/(127\.0\.0\.1|localhost)(:\d{2,5})?$/`) ensuring the desktop client refuses non-loopback or remote URLs.
- **Lines 32–46 (`HttpBridgeClient` constructor):** Marks `readonly mode = 'live'`, strips trailing slashes, throws immediately if `isAllowedLoopbackUrl(clean)` is false, and stores `baseUrl`, in-memory `token`, and `timeoutMs` (default `8000`).
- **Lines 48–75 (`request`):** Wraps `fetch()` with `AbortController` timeout handling, sets `Content-Type: application/json`, attaches `X-Jarvis-Token` on all authenticated routes (`!skipAuth`), parses JSON safely, and throws the server's `error` message on non-2xx responses.
- **Lines 77–99:** Typed methods for `getHealth()` (unauthenticated ping), `getSnapshot()`, `getPreflight()`, `getVoiceStatus()`, `getTrayState()`, and `sendChat()`.
- **Lines 101–161 (`streamChat`):**
  - Sends `POST /v1/chat/stream` with `Accept: text/event-stream` and `X-Jarvis-Token`.
  - **Lines 113–122:** If `!res.ok`, **only** falls back to `sendChat()` on `404`; all other HTTP errors (e.g., `401`, `403`, `500`) throw immediately rather than silently retrying.
  - **Lines 124–160:** Reads chunks incrementally via `ReadableStreamDefaultReader` + `TextDecoder`, parses `event:` / `data:` SSE frames (`task.received`, `task.routed`, `message.delta`, `done`), ignores malformed frames safely, and returns the final `ChatDispatchResult`.
- **Lines 163–209:** Typed methods for memory CRUD (`createMemory`, `updateMemory`, `deleteMemory`), `decideApproval`, `cancelTask`, `updateSettings`, `emergencyStop`, and `resumeSystem`.
- **Lines 211–213 (`isTauriEnvironment`):** Detects native Tauri runtime by checking `'__TAURI_INTERNALS__' in window`.

### C. `desktop/src/context/JarvisContext.tsx` (670 lines)
- **Lines 1–30:** Imports React hooks, Tauri `invoke`, `FixtureBridgeClient`, `HttpBridgeClient`, `isTauriEnvironment`, and shared contract types.
- **Lines 32–84:** Defines `ToastNotice`, `TauriBridgeInfo`, `JarvisContextValue`, and `JarvisProviderProps`.
- **Lines 86–113 (`JarvisProvider` state):**
  - Defaults `bridgeMode` to `initialClient?.mode ?? 'live'` (never `'fixtures'`).
  - Defaults `connectionState` to `'disconnected'` when no `initialClient` is passed.
  - Stores `clientRef` as `null` when no `initialClient` is passed (no silent fixture instance).
  - Tracks `clientRevision` so heartbeat polling restarts cleanly when connecting/disconnecting, and `autoStartAttemptedRef` so React StrictMode double-mounts don't spawn duplicate startup attempts.
- **Lines 115–149 (`dismissToast`, `pushToast`, `syncTrayState`):** Manages transient notifications and pushes typed `TrayStateSnapshot` updates to the Tauri host (when running inside Tauri).
- **Lines 151–181 (`refresh`):** Handles `'offline'` mode, returns an honest disconnected message when `clientRef.current` is `null`, otherwise fetches `getSnapshot()` and updates `connectionState` + tray state.
- **Lines 183–246 (Initial live startup effect):**
  - If `initialClient` was injected (e.g., tests), calls `refresh()`.
  - In browser-only mode (no Tauri), leaves `clientRef.current = null`, sets `connectionState = 'disconnected'`, and displays instructions to start the bridge manually and paste its ephemeral token in Settings.
  - In Tauri mode, calls `invoke('get_bridge_info')`; if not already running with a token, calls `invoke('start_local_bridge', { port: 8765 })`; verifies `/v1/health` and `/v1/snapshot` via `HttpBridgeClient`. On any failure, clears `clientRef`, sets `snapshot = null`, `connectionState = 'disconnected'`, and surfaces the real error—**zero silent fallback to fixtures**.
- **Lines 248–288 (Heartbeat & bounded reconnect):** Runs only when `bridgeMode === 'live'` and `clientRef.current?.mode === 'live'`. Polls `/v1/health` every 10s; on failure, switches to `'reconnecting'` then `'disconnected'` with bounded exponential backoff (capped at `15000ms`).
- **Lines 290–300:** Global keyboard shortcut `Ctrl/Cmd + Shift + X` opens the Emergency Stop modal from any view.
- **Lines 302–351 (`connectBridge`):** Explicit user-driven switching between `'live'`, `'offline'`, and opt-in `'fixtures'`.
- **Lines 353–404 (`startManagedBridge`, `stopManagedBridge`, `runPreflight`, `getVoiceStatus`):** Wraps Tauri lifecycle commands and read-only contract queries. `stopManagedBridge` clears `clientRef.current` and `sessionToken` and transitions cleanly to `'disconnected'`.
- **Lines 406–549 (`runAction`, `abortStream`, `sendChat`, CRUD/settings actions):** Guards against offline/disconnected state, streams chat deltas with abort support, and refreshes authoritative snapshot state after each action.
- **Lines 551–593 (`triggerEmergencyStop`, `resumeFromStop`):** Aborts active stream and browser `speechSynthesis`, notifies backend `/v1/emergency-stop` if connected, terminates managed Tauri bridge subprocess via `emergency_stop_bridge`, clears `clientRef`/`sessionToken`, and notifies the user.
- **Lines 595–670:** Memoizes context value and exports `useJarvis()` hook.

### D. `desktop/src-tauri/src/lib.rs` (428 lines)
- **Lines 1–26:** Module security doc comment, imports, constants (`DEFAULT_BRIDGE_HOST = "127.0.0.1"`, `DEFAULT_BRIDGE_PORT = 8765`, `BRIDGE_SCRIPT_REL = "jarvis_desktop_bridge/server.py"`, `MAX_STDERR_BYTES = 2048`), and thread-safe `BridgeState` struct.
- **Lines 28–57:** Serde structs `BridgeInfo`, `TrayStateSnapshot`, and `DesktopDiagnostics`.
- **Lines 59–75 (`generate_ephemeral_token`):** Reads 32 random bytes from `/dev/urandom` on Unix (hex-encoded 64 chars) with a timestamp+PID fallback on non-Unix.
- **Lines 77–128 (`resolve_bridge_script`, `resolve_python_executable`):**
  - Resolves `jarvis_desktop_bridge/server.py` using `JARVIS_REPO_ROOT`, relative paths (`..` and `.`), ancestor walk from `current_exe()` (for launched `.app` bundles), and compile-time `CARGO_MANIFEST_DIR` workspace fallback.
  - Resolves `python3` using `JARVIS_PYTHON`, macOS standard paths (`/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `/usr/bin/python3`), or PATH `"python3"`.
- **Lines 130–178 (`read_child_stderr_snippet`, `wait_for_loopback_ready`):**
  - Reads up to 2 KiB of stderr on failure and redacts the ephemeral token if present.
  - Polls `GET /v1/health` on `127.0.0.1:<port>` until `200 OK`, failing fast if the child exits prematurely.
- **Lines 180–215 (`request_graceful_shutdown`, `terminate_managed_bridge`):** Sends authenticated `POST /v1/shutdown`, waits up to `1200ms`, then falls back to `kill()` + `wait()` so no orphaned Python process remains.
- **Lines 217–345 (Tauri commands):**
  - `get_desktop_diagnostics`: reports OS/arch/version, loopback-only flag, and `excluded_inputs`.
  - `get_bridge_info`: checks child liveness, returns `mode: "live"` when running or `"disconnected"` otherwise (omitting token when stopped).
  - `start_local_bridge`: refuses ports `< 1024`, reuses already-running managed child (reporting its actual stored port), spawns Python with `JARVIS_BRIDGE_TOKEN` in env (not CLI args), waits for readiness (up to 5s), drops stderr pipe once healthy so the child never blocks, and returns `BridgeInfo`.
  - `stop_local_bridge` / `emergency_stop_bridge`: graceful vs immediate termination.
  - `update_tray_status` / `get_tray_status`: stores typed `TrayStateSnapshot`.
- **Lines 347–385 (`run`):** Registers commands and binds `terminate_managed_bridge(..., true)` to both `WindowEvent::Destroyed` and `RunEvent::ExitRequested | RunEvent::Exit`.
- **Lines 387–428 (`#[cfg(test)] mod tests`):** 3 offline Rust unit tests covering bridge script resolution, distinct token generation, and excluded visual inputs.

---

## 3. Read-Only Entry-Point Summary (Backend & Bridge — `[CHANGING]`)

- **`jarvis/cli.py` (404 lines):** CLI entry point (`typed`, `status`, `list`, `approve`, `memory set/get`, `help`). Performs anchored intent matching (`match_intent_anchored`), typed argument extraction (`extract_args`), local-first route determination (`determine_route_anchored`), and SQLite task persistence via `TaskRepository`. Does **not** make external API calls in P0 mode.
- **`jarvis_desktop_bridge/server.py` (1,146 lines, `[CHANGING]`):** Loopback-only Python HTTP/SSE bridge (`ThreadingHTTPServer`). Validates `Host`, `Origin`, and constant-time `X-Jarvis-Token` (`hmac.compare_digest`), enforces `64 KiB` body limit, redacts secrets, exposes `/v1/health`, `/v1/snapshot`, `/v1/preflight`, `/v1/voice/status`, `/v1/tray/state`, `/v1/chat`, `/v1/chat/stream`, `/v1/memories`, `/v1/approvals/<id>/decide`, `/v1/tasks/<id>/cancel`, `/v1/settings`, `/v1/emergency-stop`, `/v1/resume`, and `/v1/shutdown`.
