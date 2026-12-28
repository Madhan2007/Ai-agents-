# JARVIS — Local-First Personal AI Assistant (`v1.1` Prototype)

A single-user, local-first personal assistant for **text and local voice** interaction, built to preserve AI provider quotas, enforce deterministic safety policies independent of model output, and keep all personal state locally in SQLite.

> **Prototype Status:** Reviewed `v1.1` MVP prototype (`integration/jarvis-mvp`). Core local orchestration, authenticated loopback bridge, SQLite persistence, policy tier enforcement (`R0`–`R3`), quota caps (`$0.00` default), Emergency Stop, and desktop UI are implemented and regression-tested. **Live OpenCode/AGY CLI inference, OS sandbox verification (`E01`/`E02`/`E05`/`E06`), and complete human microphone voice validation remain pending live verification.** This prototype is not claimed to be production-ready.

---

## 1. Problem Statement & Design Goals

- **Quota & Cost Control:** Simple commands (time, status, local notes) should not consume cloud LLM quotas or incur paid API charges.
- **Deterministic Safety:** Model outputs, retrieved content, and MCP results are treated as **untrusted data**. Destructive actions (`R3` in `P0` mode) and ungranted side effects (`R2`) are blocked by a deterministic Policy Broker regardless of what a model or voice transcript proposes.
- **Offline Resilience & Privacy:** Deterministic commands and local state remain available offline; raw private transcripts, audio buffers, and API keys are excluded from logs and Git.
- **Scope Boundaries:** Text and local audio only. **Image, camera, video, and visual-screen perception are excluded in this release.**

---

## 2. Technology Stack

| Layer | Technologies |
|---|---|
| **Core Backend** | Python 3.15 modular monolith (`jarvis/`), `asyncio`, `sqlite3`, typed contracts |
| **Loopback Bridge** | Python stdlib HTTP/JSON + SSE server (`jarvis_desktop_bridge/server.py`, zero external Python deps) |
| **Desktop Frontend** | React 19, TypeScript, Tailwind CSS v4, Vite (`desktop/`) |
| **Native Desktop Shell** | Tauri v2 / Rust (`desktop/src-tauri/`, `core:default` capability only) |
| **Voice Services** | Python (`jarvis_voice_services/`), `whisper.cpp` / `faster-whisper` STT, `macos_say` TTS |
| **Testing & Tooling** | Python `unittest`, Vitest, `tsc`, Vite build, Cargo `check`/`test` |

---

## 3. High-Level Architecture & Complete Workflow

```
+-------------------------------------------------------------------+
|  JARVIS Desktop UI (Tauri v2 / React 19 + TypeScript)             |
|  Chat | Voice | Active Task | History | Memory | Engines | Quota  |
|  Permissions | Activity Logs | Settings | Setup Wizard | Stop     |
+---------------------------------+---------------------------------+
                                  | HTTP/SSE Loopback (127.0.0.1:8765)
                                  | X-Jarvis-Token + Host/Origin check
                                  v
+-------------------------------------------------------------------+
|  Python Desktop Bridge (jarvis_desktop_bridge/server.py)          |
+---------------------------------+---------------------------------+
                                  |
        +-------------------------+-------------------------+
        v                         v                         v
+---------------+       +-------------------+     +-----------------+
| Orchestrator  | <---> |  Policy Broker    |     | Voice Session   |
| (Local-first) |       |  (R0-R3, E-Stop)  |     | Controller      |
+-------+-------+       +-------------------+     +-----------------+
        |
        +---> 1. Deterministic Local Commands (time, status, memory, denials)
        +---> 2. OpenCode CLI (Primary agent engine — E01/E06 pending)
        +---> 3. Antigravity / AGY (Backup agent engine — E02/E05 pending)
        +---> 4. Auxiliary APIs: Groq -> OpenRouter -> Gemini (Disabled P0)
        |
        v
+-------------------------------------------------------------------+
|  SQLite Repository (Tasks, Messages, Memories, Grants, Stop Latch)|
+-------------------------------------------------------------------+
```

### Request & Safety Workflow
1. **Authentication:** The loopback bridge binds strictly to `127.0.0.1`, validates `Host` and `Origin` headers, and requires a constant-time `X-Jarvis-Token`.
2. **Emergency Stop Gate:** If Emergency Stop (`Ctrl/Cmd+Shift+X`) is latched (persisted across restarts in SQLite), all new chat and voice dispatches are blocked (`CANCELLED`) until an explicit **Resume** after reconciliation.
3. **Local-First Routing:** Deterministic local commands (`what time is it`, `status`, `remember ...`) execute locally with zero external API calls.
4. **Policy Enforcement (`R0`–`R3`):** `R0` (read-only/local) runs without elevation; `R2` requires a single-use, task-bound approval grant; `R3` (destructive deletion such as `delete old logs`) is denied in `P0` mode.
5. **Quota Protection:** Auxiliary APIs (`Groq → OpenRouter → Gemini API`) are disabled by default (`P0`), paid overage is locked at `$0.00`, and a `20%` reserve margin is enforced.

---

## 4. Module Structure

- `jarvis/` — Core orchestrator (`application/orchestrator.py`), SQLite persistence (`domain/sqlite_repo.py`), policy broker (`security/policy_broker.py`), engine adapters (`infrastructure/opencode_adapter.py`, `infrastructure/agy_adapter.py`), auxiliary gateway & quota manager (`infrastructure/auxiliary_gateway.py`, `infrastructure/quota_manager.py`), and CLI (`cli.py`).
- `jarvis_desktop_bridge/` — Secured loopback HTTP/SSE bridge (`server.py`), environment preflight (`preflight.py`), and security/voice integration tests (`tests/`).
- `jarvis_voice_services/` — Audio capture & VAD (`audio/`), local STT (`stt/`), TTS (`tts/`), two-phase push-to-talk + transcript review controller (`orchestrator/session_controller.py`), diagnostics (`diagnostics/`), and unit/stress tests (`tests/`).
- `desktop/` — Tauri v2 + React 19 + TypeScript desktop UI (`src/components/views/`), HTTP/SSE client (`src/bridge/httpClient.ts`), opt-in fixture client (`src/bridge/fixtureClient.ts`), and Rust shell (`src-tauri/`).
- `docs/` — Engineering baseline, PRD, architecture, security docs, and [assignment documentation](docs/assignment/README.md).

---

## 5. Installation & Startup Commands

### Prerequisites
- Python `3.11+` (tested on `3.15.2`; zero external Python packages required for core/bridge)
- Node.js `20+` & npm (tested on Node `26.13.1`, npm `11.20.0`)
- Rust / Cargo (for native Tauri builds, tested on `1.99.1`)

### Option A: Browser-Based Frontend + Live Python Bridge
1. Start the Python bridge:
   ```bash
   PYTHONPATH=. python3 jarvis_desktop_bridge/server.py --host 127.0.0.1 --port 8765
   ```
   Copy the ephemeral session token printed to stdout.
2. Start the frontend dev server:
   ```bash
   cd desktop && npm install && npm run dev
   ```
3. Open `http://127.0.0.1:1420/`, go to **Settings**, paste the session token, and click **Apply connection** (confirm top bar shows `Live local bridge` and `Policy R0`).

### Option B: Native Tauri Desktop Shell
```bash
cd desktop && npm install && npm run tauri:dev
```
In Tauri native mode, `src-tauri` spawns and authenticates the loopback bridge automatically with an ephemeral token.

---

## 6. Verified Prototype Features & Test Evidence

Verified on `integration/jarvis-mvp` (2026-12-28):

| Suite | Command | Result |
|---|---|---|
| Core backend & integration | `PYTHONPATH=. python3 -m unittest discover -s jarvis/tests -v` | **11/11 passed** (`0.063s`) |
| Desktop & voice bridge | `PYTHONPATH=. python3 -m unittest discover -s jarvis_desktop_bridge/tests -v` | **29/29 passed** (`17.663s`) |
| Voice services | `PYTHONPATH=. python3 -m unittest discover -s jarvis_voice_services/tests -v` | **58/58 passed** (`1.773s`) |
| Frontend typecheck, Vitest & build | `cd desktop && npm run typecheck && npm test && npm run build` | **27/27 passed**, build clean (`2.30s`) |
| Native Rust check & tests | `cd desktop/src-tauri && cargo check --offline && cargo test --offline` | **4/4 passed** |

Live bridge & UI verification also confirmed:
- Authenticated loopback connection (`401` on invalid/missing `X-Jarvis-Token`).
- Deterministic `what time is it` and `status` execution with SQLite task/memory persistence.
- `delete old logs` denied under `Policy R3` (`DENIED`).
- Emergency Stop latching across restart and blocking new requests until explicit Resume.
- Auxiliary APIs disabled by default, `$0.00` paid budget cap, and no silent fallback to Test Fixtures.

---

## 7. Known Limitations & Future Enhancements

### Known Limitations
- **Unverified external agent CLI execution:** Live `OpenCode` (`E01`/`E06`) and `AGY` (`E02`/`E05`) CLI execution and OS sandbox isolation are not yet verified; external agent writes remain disabled by default.
- **Voice live human validation pending:** Audio capture, `whisper.cpp` STT, `macos_say` TTS, and session controller are unit-tested with fakes and verified at `/v1/voice/status`, but end-to-end human microphone benchmarks remain pending.
- **Auxiliary cloud inference:** Disabled by default (`P0`); live cloud inference tests require explicit owner opt-in and bounded budgets.

### Future Enhancements
- Complete `E01`–`E06` live CLI probe and OS sandbox verification gates for OpenCode and AGY.
- Execute the 60-utterance human voice benchmark (including Tamil/Tanglish review gate).
- Package signed native macOS/cross-platform desktop installers.

Start with [AGENTS.md](AGENTS.md), [docs/README.md](docs/README.md), and [docs/assignment/README.md](docs/assignment/README.md).
