# JARVIS Provisional Source Map & Learning Guide (`integration/jarvis-mvp`)

> **LEARNING AID ONLY — NOT A COMPLETED SUBMISSION.**  
> This document is a **provisional study map** created from the live `integration/jarvis-mvp` working tree on **2026-12-28** to help the student read, understand, and explain the codebase in their own words.  
> **Line-number warning:** Other agents are actively auditing and changing the **emergency-stop lifecycle** and concurrent integration files. Every line count and line reference in this document is **provisional** and **must be re-verified** after the final tree freezes.  
> **Honesty notice:** Do **not** submit this document as your assignment. Your submission requires **your own understanding of every line**, an **honest setup and demo**, and **at least three test cases including an edge case**. All real audio, live agent engines (`OpenCode`, `AGY`), optional cloud APIs (`Groq`, `OpenRouter`, `Gemini API`), and final combined-tree verification remain **`[UNVERIFIED]`**.

Related existing drafts in `docs/assignment/` (left untouched):
- [README.md](README.md) — Assignment-readiness draft (`[EVIDENCED]` / `[CHANGING]` / `[PLACEHOLDER]`).
- [source-walkthrough.md](source-walkthrough.md) — Earlier line-by-line walkthrough focused on desktop integration files.
- [demo-and-testing-checklist.md](demo-and-testing-checklist.md) — Checklist and fill-in templates for the final frozen tree.

---

## 1. Evidence Boundary: What Is Verified vs. Unverified

Use this table to keep your assignment report completely honest. Never describe offline or fake-provider checks as a live demo.

| Category | What it actually proves | Status in current tree |
|---|---|---|
| **Offline unit / integration tests (mocked/fake providers)** | Logic, state machines, HTTP/auth guards, policy denial, and UI behavior using mocked `fetch`/Tauri `invoke`, `FixtureBridgeClient`, or `Fake*` STT/TTS providers | Reported by earlier `docs/assignment/README.md` for desktop + bridge-smoke only (**not re-run** while authoring this doc). Backend, bridge unit, and voice suites must be run on the **final frozen tree**. |
| **Phase 2 screenshots (`desktop/docs/screenshots/`)** | Earlier UI layout in **simulated Test Fixtures mode** (`01-chat.png` through `05-setup-wizard.png`) | **Fixture-mode only** — not evidence of the live backend. |
| **Live local bridge + native Tauri app** | End-to-end typed chat, memory persistence, R3 denial, and emergency-stop shutdown against the real Python bridge on `127.0.0.1:8765` | **`[UNVERIFIED]`** on final combined tree. |
| **Real local audio (`capture.py` / `whisper.cpp` / `faster-whisper` / `macos_say`)** | Real microphone capture, OS mic permission, real speech-to-text accuracy, and audible interruptible TTS | **`[UNVERIFIED]`** — requires live hardware and model check. |
| **Live external engines (`OpenCode`, `AGY`) & auxiliary APIs (`Groq`, `OpenRouter`, `Gemini`)** | Real external inference, sandboxing, rate limits, and quota enforcement | **`[UNVERIFIED]`** — disabled/unprobed by default; no paid overage allowed without explicit owner consent. |
| **Combined-tree final verification & release `.app` bundle** | All 4 components passing together on the frozen commit, plus macOS bundle smoke test | **`[UNVERIFIED]`** — pending freeze after concurrent agent edits finish. |

> **Zero secrets rule:** Never paste API keys, `.env` values, raw `X-Jarvis-Token` values, or private voice transcripts into screenshots, logs, prompts, or assignment submissions.

---

## 2. How the Four Components Connect (Beginner-Friendly Overview)

Think of JARVIS like a **strict, safety-first receptionist** running on your own computer:

```mermaid
flowchart LR
    User["User (typed text or push-to-talk voice)"]
    Desktop["Desktop UI (React + Tauri)<br/>desktop/"]
    Bridge["Local Loopback Bridge<br/>127.0.0.1:8765 HTTP/SSE<br/>jarvis_desktop_bridge/"]
    Core["Core Backend & Policy Broker<br/>SQLite + R0-R3 rules<br/>jarvis/"]
    Voice["Local Voice Services<br/>Mic -> STT -> Review -> TTS<br/>jarvis_voice_services/"]
    Ext["External Engines / Aux APIs<br/>(Optional, UNVERIFIED live)"]

    User --> Desktop
    Desktop <-->|"X-Jarvis-Token<br/>JSON / SSE"| Bridge
    Bridge <-->|"Direct Python calls"| Core
    Bridge <-->|"Optional worker<br/>(fail-closed if absent)"| Voice
    Core -.->|"Only if eligible & enabled"| Ext
```

### A. Core Path (`jarvis/`) — "The Brain & Rulebook"
- **What it does:** Takes a typed request (from CLI or the bridge), figures out what kind of command it is using simple word-boundary rules first (`time`, `status`, `remember`, `open`, `delete`), checks permissions, saves tasks/notes in a local **SQLite** database, and only considers external AI engines when a task actually needs them.
- **Main flow (plain English):**
  1. **CLI entry (`jarvis/cli.py`)**: `main()` parses subcommands (`typed`, `status`, `list`, `approve`, `memory set/get`, `help`). `cmd_typed()` calls `match_intent_anchored()` to match known commands, `extract_args()` to check required fields, `determine_route_anchored()` to keep simple commands local (`Route.LOCAL`), saves a `Task` row in SQLite, and runs `execute_local_command()`. Unknown commands honestly return `UNSUPPORTED` instead of making up an answer.
  2. **Orchestrator (`jarvis/application/orchestrator.py`)**: `JARVISOrchestratorG4` is the central coordinator used by the bridge and backend tests. It enforces the priority order:
     - Deterministic local commands first (zero network calls)
     - Policy & approval checks (`ApprovalManager`, `G4ToolExecutor`, `AuditLogger`)
     - `OpenCode` primary agent engine → `AGY` backup engine (only after safe reconciliation, not on user cancel)
     - Separate auxiliary gateway (`Groq → OpenRouter → Gemini API`) — **disabled by default** with `$0.00` paid budget and requires explicit owner consent before spending money.
  3. **Domain contracts (`jarvis/domain/contracts.py`, `request_enum.py`, `models.py`, `sqlite_repo.py`)**: Plain Python data classes and enums (`Task`, `Memory`, `Preference`, `ApprovalGrant`, `QuotaReservation`, `TaskStatus`, `Route`, `PolicyTier`). They let the core talk to clean interfaces instead of hard-coding any single CLI or cloud vendor.
  4. **Security broker (`jarvis/security/policy_broker.py`)**: Independent of model output. Every tool/effect has a risk tier:
     - `R0`: read-only local (`time.read`, `status.read`, `notes.read`, `prefs.read`) — no approval needed.
     - `R1`: reversible scoped writes (`app.open`, `note.create`, `pref.set`).
     - `R2`: sensitive / requires one-time grant bound to exact task, effect, scope, and SHA-256 argument hash (`canonical_args_hash`).
     - `R3`: denied in P0 (and unknown effects **fail closed** as `R3`).
     - `safe_path()` prevents path traversal outside a base directory; `AuditLogger` appends JSON lines to `~/.jarvis/audit.log`.
  5. **Emergency stop note (`[PROVISIONAL / CHANGING]`):** `JARVISOrchestratorG4.emergency_stop()` sets `emergency_stopped = True` and tracks active cancel events. Because other agents are auditing this lifecycle, re-read this section carefully after the tree freezes.

### B. Desktop Path (`desktop/`) — "The Window & Safety Shell"
- **What it does:** A React + TypeScript interface wrapped in a **Tauri v2** native macOS shell. It shows 11 views (`Chat`, `Voice`, `Active Task`, `Task History`, `Memory`, `Permissions`, `Engines`, `Quota`, `Logs`, `Settings`, `Setup Wizard`) plus a global `EmergencyStopModal` (`Ctrl/Cmd + Shift + X`).
- **Two halves working together:**
  1. **Native Tauri host (`desktop/src-tauri/src/lib.rs`):** Runs with minimal permissions (`core:default` only). On startup it can locate `jarvis_desktop_bridge/server.py`, generate a random 32-byte ephemeral secret token (`JARVIS_BRIDGE_TOKEN` passed via environment variable, never CLI args), start the Python bridge on `127.0.0.1:8765`, wait for `GET /v1/health`, and cleanly shut down/kill the child process when the window closes.
  2. **React frontend (`desktop/src/`):**
     - `App.tsx` switches between the 11 views inside `JarvisProvider`.
     - `JarvisContext.tsx` holds app state, defaults to **`live`** mode (never silently switches to fake fixtures if the bridge fails!), polls `/v1/health` with bounded backoff, handles `Ctrl/Cmd + Shift + X`, and coordinates emergency stop / resume.
     - `bridge/httpClient.ts` only allows loopback URLs (`127.0.0.1` or `localhost`), attaches `X-Jarvis-Token` on authenticated calls, and streams chat replies over SSE (`POST /v1/chat/stream`), falling back to `POST /v1/chat` **only** on `404` (never hiding `401`/`403`/`500` errors).
     - `bridge/fixtureClient.ts` and `bridge/fixtures.ts` are strictly **opt-in** for offline UI tests and demos.

### C. Bridge Path (`jarvis_desktop_bridge/`) — "The Security Gatekeeper"
- **What it does:** A pure-stdlib Python HTTP/SSE server (`ThreadingHTTPServer`) that sits between the Desktop UI and the Python backend.
- **Why it exists:** Browsers and WebViews cannot call Python directly. The bridge exposes only a small allowlist of typed HTTP endpoints on **`127.0.0.1`** (it refuses non-loopback binds like `0.0.0.0`).
- **Key protections in `server.py`:**
  - Validates `Host` and `Origin` headers (blocking DNS rebinding and cross-site browser requests).
  - Checks `X-Jarvis-Token` using constant-time `hmac.compare_digest` (except unauthenticated `GET /v1/health`).
  - Caps request bodies at `64 KiB` (`MAX_BODY_BYTES`).
  - Redacts secret patterns (`sk-*`, `gsk_*`, `AIza*`, `Bearer ...`) via `redact_text()`.
  - Rejects forbidden voice fields (`raw_audio`, `pcm_bytes`, `audio_bytes`, `audio_base64`, `audio_url`, `remote_url`, `url`).
- **Current route groups (`[PROVISIONAL]` line refs ~1400–1570):**
  - `GET`: `/v1/health`, `/v1/snapshot`, `/v1/tasks`, `/v1/memories`, `/v1/approvals`, `/v1/engines`, `/v1/quotas`, `/v1/logs`, `/v1/settings`, `/v1/preflight`, `/v1/voice/status`, `/v1/voice/diagnostics`, `/v1/tray/state`.
  - `POST`: `/v1/chat`, `/v1/chat/stream` (SSE), `/v1/memories`, `/v1/emergency-stop`, `/v1/resume`, `/v1/voice/start`, `/v1/voice/stop`, `/v1/voice/review`, `/v1/voice/speak`, `/v1/voice/speak/stop`, `/v1/voice/cancel`, `/v1/shutdown`, `/v1/tasks/<id>/cancel`, `/v1/approvals/<id>/decide`.
  - `PATCH`: `/v1/settings`, `/v1/memories/<id>`.
  - `DELETE`: `/v1/memories/<id>`.
- **Preflight (`preflight.py`):** Read-only environment checks for the Setup Wizard (Python version, CLI tool presence, local Whisper/TTS runtimes, etc.) with `shell=False`, short timeouts, and **zero** secret values returned.

### D. Voice Path (`jarvis_voice_services/`) — "Local Ears & Mouth"
- **What it does:** Modular local-only voice pipeline with **no** camera/video input, **no** raw audio persistence by default, and **no** silent cloud fallback.
- **Two orchestrators inside this package:**
  1. `orchestrator/pipeline.py` (`VoicePipelineOrchestrator`): Full push-to-talk turn coordinator (`Microphone → Capture → STT → Optional Review → Core → TTS → Speaker`) with a non-blocking session lock (prevents overlapping sessions), feedback cooldown (prevents TTS talking into the mic), and immediate cancel.
  2. `orchestrator/session_controller.py` (`PushToTalkSessionController`): Two-phase state controller designed to embed inside `jarvis_desktop_bridge/server.py`:
     - `IDLE → start_capture() → LISTENING`
     - `LISTENING → stop_capture_and_transcribe() → TRANSCRIBING → REVIEW`
     - `REVIEW → consume_review(edited_text) → PROCESSING` (**always** pauses for explicit user review/edit — voice never bypasses R2/R3 policy)
     - `PROCESSING → speak(reply_text) → SPEAKING → IDLE` (interruptible via `stop_speaking` / `cancel`)
- **Submodules:**
  - `audio/` — device discovery, OS mic permissions, capture, pure-Python VAD/noise gate, interruptible playback.
  - `stt/` — model catalog (`base.py`), integrity checks (`integrity.py`), `whisper.cpp` (`whisper_cpp.py`), optional `faster-whisper` (`faster_whisper.py`), WER/CER evaluator (`evaluator.py`), and test-only `fake.py`.
  - `tts/` — local factory (`base.py`), macOS `say`/`afplay` (`macos_say.py`), `espeak-ng`/`piper` fallback (`generic_os.py`), speech queue (`queue.py`), and test-only `fake.py`.
  - `desktop/` — framework-agnostic hotkeys, allowlisted launcher, graceful shutdown coordinator, notifications, policy client, system info, tray state.
  - `diagnostics/service.py` — typed diagnostics snapshot for CLI doctor and UI.
  - `benchmarks/` & `scripts/` — offline/hardware benchmark runners (`[UNVERIFIED]` for real human speech).

> **Note on `jarvis/infrastructure/voice_engine.py`:** This is a separate earlier G5 interface inside `jarvis/` containing `FakeSTTEngine` and `VoiceConfig` (`enabled = False` by default) for offline testing, distinct from the newer `jarvis_voice_services/` package.

---

## 3. Original Source Inventory by Component (`[PROVISIONAL]`)

Line counts below come from `wc -l` / file inspection on 2026-12-28 (excluding `node_modules`, `target/`, `__pycache__`, and lockfiles). Git markers reflect `git status --short` at inspection time (`[MOD]` = modified, `[NEW]` = untracked, `[CLEAN]` = unmodified since HEAD).

### 3.1 Core Backend (`jarvis/`)

| File | Lines (provisional) | Git | Role |
|---|---|---|---|
| `jarvis/__init__.py` | 11 | `[CLEAN]` | Package marker |
| `jarvis/cli.py` | 404 | `[CLEAN]` | CLI entry point, anchored intent matching, local command execution |
| `jarvis/injected_clock.py` | 35 | `[CLEAN]` | Deterministic clock wrapper for tests/production |
| `jarvis/application/orchestrator.py` | 997 | `[MOD]` | Central G4 orchestrator (local → engines → aux gateway, emergency stop) |
| `jarvis/domain/contracts.py` | 215 | `[CLEAN]` | Typed enums and dataclasses (`Task`, `Memory`, `ApprovalGrant`, `QuotaReservation`, etc.) |
| `jarvis/domain/models.py` | 14 | `[CLEAN]` | Re-exports core domain models |
| `jarvis/domain/request_enum.py` | 171 | `[CLEAN]` | `RequestIntent`, `CommandResult`, `Request`, `Result`, duplicate `ApprovalGrant`, `InjectedClock` |
| `jarvis/domain/sqlite_repo.py` | 466 | `[MOD]` | SQLite persistence for tasks, memories, preferences, approvals |
| `jarvis/security/policy_broker.py` | 492 | `[MOD]` | R0–R3 tiers, `ALLOWED_EFFECTS`, `TOOL_REGISTRY`, `safe_path`, `AuditLogger`, `ApprovalManager`, `G4ToolExecutor` |
| `jarvis/infrastructure/engine_interface.py` | 288 | `[CLEAN]` | `AgentEngine` interface, circuit breaker/cooldown/session manager |
| `jarvis/infrastructure/opencode_adapter.py` | 337 | `[MOD]` | Primary agent engine adapter (`OpenCode` CLI) |
| `jarvis/infrastructure/agy_adapter.py` | 266 | `[NEW]` | Backup agent engine adapter (`Antigravity` / `AGY` CLI) |
| `jarvis/infrastructure/auxiliary_gateway.py` | 463 | `[MOD]` | Opt-in aux LLM gateway (`Groq → OpenRouter → Gemini API`), disabled by default |
| `jarvis/infrastructure/quota_manager.py` | 290 | `[MOD]` | Usage budgets, reserve margin, fail-closed checks |
| `jarvis/infrastructure/voice_engine.py` | 382 | `[CLEAN]` | Earlier G5 voice interface with `FakeSTTEngine` |
| `jarvis/tests/test_integration.py` | 320 | `[CLEAN]` | Core/CLI/G4/quota/memory/approval unit tests |
| `jarvis/tests/test_backend_integration.py` | 332 | `[NEW]` | Engine routing, failover, aux order, SQLite persistence, approval binding tests |

### 3.2 Desktop App & Tauri Host (`desktop/`)

| File | Lines (provisional) | Git | Role |
|---|---|---|---|
| `desktop/src/App.tsx` | 56 | `[CLEAN]` | Root shell, 11-view `switch` router, global `EmergencyStopModal` |
| `desktop/src/main.tsx` | 10 | `[CLEAN]` | React entry point |
| `desktop/src/index.css` | 155 | `[MOD]` | Global styles / tokens |
| `desktop/src/types/jarvis.ts` | 411 | `[MOD]` | Shared TypeScript contracts matching bridge JSON/SSE |
| `desktop/src/utils/format.ts` | 47 | `[CLEAN]` | Formatting helpers |
| `desktop/src/context/JarvisContext.tsx` | 825 | `[MOD]` | App state, live auto-start, heartbeat, SSE streaming, emergency stop |
| `desktop/src/bridge/httpClient.ts` | 271 | `[MOD]` | Loopback-only HTTP/SSE client with `X-Jarvis-Token` |
| `desktop/src/bridge/fixtureClient.ts` | 641 | `[MOD]` | Opt-in simulated client for offline tests/demos |
| `desktop/src/bridge/fixtures.ts` | 399 | `[CLEAN]` | Static fixture datasets |
| `desktop/src/components/layout/AppShell.tsx` | 353 | `[MOD]` | Navigation chrome, status header, fixture/offline banners |
| `desktop/src/components/layout/EmptyState.tsx` | 47 | `[MOD]` | Reusable empty-state panel |
| `desktop/src/components/layout/StatusBadge.tsx` | 140 | `[MOD]` | Typed status pill component |
| `desktop/src/components/ui/` (6 files) | 816 total | `[NEW]` | `ActivityRibbon.tsx` (160), `AgentGateCard.tsx` (148), `AgentRelay.tsx` (266), `PillNav.tsx` (74), `SignalOrb.tsx` (108), `SpotlightCard.tsx` (68) |
| `desktop/src/components/views/ActiveTaskView.tsx` | 159 | `[MOD]` | Active task progress & cancel UI |
| `desktop/src/components/views/ChatView.tsx` | 252 | `[MOD]` | Text-only composer (no file/image input), streaming reply display |
| `desktop/src/components/views/EmergencyStopModal.tsx` | 152 | `[MOD]` | Global Emergency Stop confirmation/status modal (`[CHANGING]`) |
| `desktop/src/components/views/EnginesView.tsx` | 118 | `[MOD]` | OpenCode / AGY engine status view |
| `desktop/src/components/views/LogsView.tsx` | 138 | `[MOD]` | Audit/runtime logs view |
| `desktop/src/components/views/MemoryView.tsx` | 213 | `[MOD]` | Memory CRUD UI |
| `desktop/src/components/views/PermissionsView.tsx` | 96 | `[MOD]` | Pending approval grants approve/deny UI |
| `desktop/src/components/views/QuotaView.tsx` | 144 | `[MOD]` | Auxiliary budget & reserve margin view |
| `desktop/src/components/views/SettingsView.tsx` | 316 | `[MOD]` | Bridge mode/token, engine flags, privacy settings |
| `desktop/src/components/views/TaskHistoryView.tsx` | 197 | `[MOD]` | Task list & status history |
| `desktop/src/components/views/VoiceView.tsx` | 575 | `[MOD]` | Push-to-talk UI, transcript review/edit, mute, stop audio |
| `desktop/src/components/views/WizardView.tsx` | 320 | `[MOD]` | Setup wizard backed by `/v1/preflight` |
| `desktop/src-tauri/src/lib.rs` | 428 | `[MOD]` | Tauri v2 native host, ephemeral token, managed Python bridge lifecycle, 3 Rust unit tests |
| `desktop/src-tauri/src/main.rs` | 6 | `[CLEAN]` | Calls `lib::run()` |
| `desktop/src-tauri/capabilities/default.json` | 9 | `[CLEAN]` | Minimal `core:default` permission manifest |
| `desktop/scripts/smoke_test_macos_bundle.py` | 141 | `[CLEAN]` | Bridge-only & `.app` bundle smoke test script |
| `desktop/src/test/App.test.tsx` | 493 | `[MOD]` | React UI & Tauri auto-start/failure tests |
| `desktop/src/test/client.test.ts` | 210 | `[MOD]` | `HttpBridgeClient` loopback, auth, and SSE tests |
| `desktop/src/test/setup.ts` | 6 | `[CLEAN]` | Vitest setup |

### 3.3 Local Loopback Bridge (`jarvis_desktop_bridge/`)

| File | Lines (provisional) | Git | Role |
|---|---|---|---|
| `jarvis_desktop_bridge/__init__.py` | 4 | `[CLEAN]` | Package marker |
| `jarvis_desktop_bridge/preflight.py` | 325 | `[CLEAN]` | Read-only environment/hardware/tool probes |
| `jarvis_desktop_bridge/server.py` | 1,585–1,633* | `[MOD]` | Secured `127.0.0.1` HTTP/SSE bridge, voice/chat/CRUD/stop endpoints |
| `jarvis_desktop_bridge/tests/test_bridge.py` | 405 | `[MOD]` | Security, loopback, replay protection, settings, SSE `"stop"` tests |
| `jarvis_desktop_bridge/tests/test_voice_bridge.py` | 334 | `[NEW]` | Voice bridge token, forbidden-field, PTT review, estop, fail-closed tests |

*\*Note on drift:* `wc -l` returned `1585` lines and a subsequent `read_file` returned `1633` lines during this session because another agent is actively modifying `server.py`. Treat all line numbers in `server.py` as **provisional**.

### 3.4 Local Voice & Desktop Services (`jarvis_voice_services/`)

| Subpackage / File | Lines (provisional) | Git | Role |
|---|---|---|---|
| `__init__.py` | 130 | `[CLEAN]` | Public exports |
| `config.py` | 294 | `[CLEAN]` | Typed config & validation (rejects paid cloud/camera/video/shell metacharacters) |
| `contracts.py` | 837 | `[CLEAN]` | Protocols, dataclasses, `VoiceSessionState` |
| `audio/capture.py` | 635 | `[MOD]` | Local push-to-talk audio capture |
| `audio/devices.py` | 289 | `[CLEAN]` | Audio device discovery & selection |
| `audio/permissions.py` | 191 | `[CLEAN]` | OS mic permission inspection |
| `audio/playback.py` | 150 | `[CLEAN]` | Interruptible local audio playback |
| `audio/vad.py` | 209 | `[CLEAN]` | Pure-Python VAD, noise floor, PCM helpers |
| `orchestrator/backend_adapter.py` | 238 | `[MOD]` | Bridges voice pipeline to JARVIS Core ports |
| `orchestrator/pipeline.py` | 490 | `[MOD]` | End-to-end voice turn orchestrator |
| `orchestrator/session_controller.py` | 851 | `[NEW]` | Two-phase PTT controller for bridge/UI |
| `orchestrator/state_machine.py` | 178 | `[CLEAN]` | Strict finite state machine for voice turns |
| `stt/base.py`, `integrity.py`, `whisper_cpp.py`, `faster_whisper.py`, `evaluator.py`, `fake.py` | 1,312 total | `whisper_cpp.py` `[MOD]`; others `[CLEAN]` | Local STT catalog, SHA/size integrity checks, engines, eval, test fake |
| `tts/base.py`, `macos_say.py`, `generic_os.py`, `queue.py`, `fake.py` | 799 total | `[CLEAN]` | Local TTS factory, OS adapters, interruptible queue, test fake |
| `desktop/hotkeys.py`, `launcher.py`, `lifecycle.py`, `notifications.py`, `policy_client.py`, `system_info.py`, `tray.py` | 1,402 total | `[CLEAN]` | Framework-agnostic desktop helper services |
| `diagnostics/service.py` | 285 | `[MOD]` | Typed diagnostics snapshot for UI / CLI doctor |
| `benchmarks/run_benchmarks.py` | 186 | `[CLEAN]` | Benchmark harness (`[UNVERIFIED]` live) |
| `scripts/benchmark_hardware.py` (337), `guided_human_benchmark.py` (158), `setup_macos_voice.sh` (130) | 625 total | `[CLEAN]` | Hardware/human benchmark scripts & setup script |
| `tests/` (8 test files) | 1,718 total | `test_audio.py`, `test_release_readiness.py` `[MOD]`; `test_session_controller.py`, `test_session_lifecycle_stress.py` `[NEW]` | Unit, security, orchestrator, stress, and release-readiness tests |

---

## 4. Walkthrough Coverage Map & Remaining Explanations Needed

### 4.1 What [source-walkthrough.md](source-walkthrough.md) Already Covers (and Drift Found)

| File | Coverage in `source-walkthrough.md` | Current size vs. old walkthrough | Action needed after tree freezes |
|---|---|---|---|
| `desktop/src/App.tsx` | Line-by-line | 56 vs. 56 lines (match) | Quick sanity check only |
| `desktop/src/context/JarvisContext.tsx` | Line-by-line | **825 vs. 670 lines (+155 lines drift)** | **Re-do line numbers & explain new voice/emergency-stop code** |
| `desktop/src/bridge/httpClient.ts` | Line-by-line | **271 vs. 214 lines (+57 lines drift)** | **Re-do line numbers & explain new voice endpoints/abort behavior** |
| `desktop/src-tauri/src/lib.rs` | Line-by-line | 428 vs. 428 lines (`[MOD]` in git) | Re-verify diff and emergency-stop termination lines |
| `jarvis/cli.py` | Brief summary only | 404 vs. 404 lines | Add full line-by-line walkthrough |
| `jarvis_desktop_bridge/server.py` | Brief summary only | **1,585–1,633 vs. 1,146 lines (+439–487 lines drift)** | **Add full line-by-line walkthrough** (especially voice + estop routes) |

### 4.2 Every Remaining File Requiring Line-by-Line Explanation After Freeze

The assignment requires the student's **own understanding of every line** they submit/rely on. Prioritized checklist for study after the final tree stabilizes:

1. **Core Backend (High Priority)**
   - `jarvis/cli.py` (full walkthrough; note two observed quirks to understand/verify: `extract_args()` line ~200 returns a Python `set` literal `{f'missing: {missing}'}` instead of a `dict`, and `cmd_typed()` calls `execute_local_command()` without invoking `JARVISOrchestratorG4`).
   - `jarvis/application/orchestrator.py` (local dispatch, approval flow, OpenCode→AGY failover, auxiliary gateway gating, **emergency-stop lifecycle**).
   - `jarvis/security/policy_broker.py` (`ALLOWED_EFFECTS`, `canonical_args_hash`, `safe_path`, `ApprovalManager`, `G4ToolExecutor`, `AuditLogger`).
   - `jarvis/domain/contracts.py` & `jarvis/domain/request_enum.py` (note duplicate `ApprovalGrant` definition across both files).
   - `jarvis/domain/sqlite_repo.py` (tables, queries, persistence across restarts).
   - `jarvis/infrastructure/engine_interface.py`, `opencode_adapter.py`, `agy_adapter.py`, `auxiliary_gateway.py`, `quota_manager.py`, `voice_engine.py`.
2. **Local Bridge (High Priority)**
   - `jarvis_desktop_bridge/server.py` (security checks, token/Origin/Host validation, redaction, chat/SSE, approvals, memory CRUD, voice routes, **emergency-stop / resume / shutdown**).
   - `jarvis_desktop_bridge/preflight.py` (read-only probes, why no secrets leak).
3. **Desktop UI & Tauri (Medium-High Priority)**
   - Re-verify `JarvisContext.tsx`, `httpClient.ts`, and `lib.rs` (drifted/modified).
   - `desktop/src/types/jarvis.ts`, `desktop/src/bridge/fixtureClient.ts`, `desktop/src/bridge/fixtures.ts`.
   - `desktop/src/components/views/ChatView.tsx`, `VoiceView.tsx`, `EmergencyStopModal.tsx`, `PermissionsView.tsx`, `MemoryView.tsx`, `SettingsView.tsx`, `WizardView.tsx`, `ActiveTaskView.tsx`, `TaskHistoryView.tsx`, `EnginesView.tsx`, `QuotaView.tsx`, `LogsView.tsx`.
   - `desktop/src/components/layout/` (`AppShell.tsx`, `EmptyState.tsx`, `StatusBadge.tsx`) and `desktop/src/components/ui/` (6 new components).
   - `desktop/scripts/smoke_test_macos_bundle.py`, `desktop/src-tauri/capabilities/default.json`, `desktop/src-tauri/src/main.rs`.
4. **Voice Services (Medium Priority — prioritize active path)**
   - `jarvis_voice_services/orchestrator/session_controller.py`, `pipeline.py`, `state_machine.py`, `backend_adapter.py`.
   - `jarvis_voice_services/config.py`, `contracts.py`, `diagnostics/service.py`.
   - `jarvis_voice_services/audio/` (`capture.py`, `devices.py`, `permissions.py`, `playback.py`, `vad.py`).
   - `jarvis_voice_services/stt/` (`base.py`, `integrity.py`, `whisper_cpp.py`, `faster_whisper.py`, `evaluator.py`, `fake.py`).
   - `jarvis_voice_services/tts/` (`base.py`, `macos_say.py`, `generic_os.py`, `queue.py`, `fake.py`).
   - `jarvis_voice_services/desktop/` (7 helper modules) and `benchmarks/` / `scripts/` (note clearly which ones are optional/unverified).
5. **Test Suites (Explain at least 3 cases including an edge case)**
   - Pick **3+ tests you actually ran on the final frozen tree** and understand line-by-line—for example:
     - **Normal case:** deterministic local command (`test_deterministic_chat_and_delete_denial` or `auto-starts the managed bridge in Tauri and connects over loopback`).
     - **Safety/security case:** `test_open_app_requests_approval_and_blocks_replay` or `test_requires_valid_token` or `test_g4_security`.
     - **Edge case:** `defaults to live backend mode and never silently falls back to Test Fixtures in browser mode`, `rejects 401 from /v1/chat/stream instead of silently retrying /v1/chat`, `only permits loopback URLs for HTTP bridge`, or `test_emergency_stop_cancels_active_turn`.

---

## 5. Student Self-Check Before Writing Final Submission

- [ ] Tree is frozen (no other agents still editing `emergency_stop`, `server.py`, `JarvisContext.tsx`, or `voice_services`).
- [ ] Re-checked exact line numbers for every file I reference in my final report.
- [ ] Ran the final combined-tree tests myself and pasted only real outputs (no invented numbers).
- [ ] Explained **at least three test cases including an edge case** in my own words.
- [ ] Honestly separated **offline/mocked tests** from **live demo** and kept **unverified** items (real audio, live OpenCode/AGY, aux APIs, macOS bundle if unbuilt) clearly labeled.
- [ ] Verified **zero secrets, tokens, or personal transcripts** appear in any file, screenshot, or video.
