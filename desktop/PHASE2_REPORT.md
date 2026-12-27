# JARVIS Desktop — Phase 2 Refinement Report

Branch: `feature/desktop-ui` (continuing from `d36e5ef`)  
Boundary compliance: **Zero** modifications to OpenCode's `jarvis/` backend or `feature/voice-desktop-services`.

## 1. Visual Inspection & Polish

Inspected all 11 views plus the Emergency Stop modal at `1280×820` and responsive tablet width `768×900` in Chromium, then fixed identified defects and re-verified **6/6 checks PASS** with **zero console errors, zero warnings, and zero failed network resources**:

- Added inline SVG favicon in `desktop/index.html` (eliminated the sole `/favicon.ico` 404).
- Fixed mobile/tablet off-screen drawer accessibility (`invisible lg:visible` when closed) and added an in-drawer header + close button.
- Tightened `VoiceView` vertical padding, added flow chevrons between pipeline states, muted `Stop audio` when idle, and clarified `Mute TTS`/`Unmute TTS`.
- Improved disabled primary button contrast across `ChatView`, `VoiceView`, `MemoryView`, and `WizardView`.
- Tightened short message bubbles (`w-fit max-w-[85%] sm:max-w-[72ch]`) and displayed full distinguishing task IDs (`#fix-task-101` etc.) in Chat and Activity logs.
- Sorted `TaskHistoryView` descending by `updated_at`, highlighted selected row with left accent border, and color-coded receipt step statuses.
- Added syntax highlighting (`+` green, `-` red, `@@` cyan) to `PermissionsView` diff preview and subtle tier tints on R0–R3 cards.
- Added search and level filters (`info`, `warning`, `error`) to `LogsView`.
- Distinguished `Usage: unknown` badge (`warn`) from `estimated` (`info`) and labeled the 80% usable cap reserve line in `QuotaView`.
- Shortened `SettingsView` policy label to `"R0 — Read-only (recommended)"` (no clipping), dimmed disabled loopback inputs, and added `Stop bridge` + live `connectionState` indicator.
- Focused `Cancel` by default inside `EmergencyStopModal`, widened to `max-w-lg`, and matched dark-theme checkbox rendering.

### Verified Retina Screenshots (`1280×820`)
- [01-chat.png](docs/screenshots/01-chat.png)
- [02-voice.png](docs/screenshots/02-voice.png)
- [03-permissions.png](docs/screenshots/03-permissions.png)
- [04-settings.png](docs/screenshots/04-settings.png)
- [05-setup-wizard.png](docs/screenshots/05-setup-wizard.png)

## 2. Setup Wizard & Real Preflight Checks
Upgraded `WizardView` to a 5-step flow whose first step executes real read-only host checks (`GET /v1/preflight` via `jarvis_desktop_bridge/preflight.py`), covering all 7 required items:
1. Python environment
2. OpenCode installation
3. Antigravity (AGY) installation
4. Voice engine availability (`whisper-cli`, `faster-whisper`, local GGML models, native TTS)
5. Microphone & speaker availability
6. Local SQLite database readiness
7. Provider configuration (env presence only — zero secret values exposed)

Test Fixtures mode clearly badges these checks as **`Simulated fixture checks`**.

## 3. Shared Contracts, Streaming & Bridge Security Delegation
- Extended `desktop/src/types/jarvis.ts` with `PreflightReport`, `VoiceStatusContract`, `TrayStateSnapshot`, `StreamEvent`, and `ConnectionState`.
- Added SSE streaming endpoint `POST /v1/chat/stream` with live incremental `streamingDraft` rendering and abort/cancel support in `ChatView`.
- Added `POST /v1/tasks/<id>/cancel` (fixing the previously missing endpoint), `GET /v1/voice/status`, `GET /v1/tray/state`, and `POST /v1/shutdown`.
- **No policy bypass**: `jarvis_desktop_bridge/server.py` delegates chat routing to `jarvis.cli` (returning truthful `UNAVAILABLE` if backend is absent) and delegates `decide_approval` strictly to `jarvis.security.policy_broker.ApprovalManager` (refusing to approve R2 grants without the real backend broker, and blocking R3 approvals unconditionally).
- Removed shadowed duplicate `cancel_task` definition discovered by unit testing.

## 4. Application Lifecycle (`desktop/src-tauri/src/lib.rs`)
- Startup readiness probe (`wait_for_loopback_ready` on `127.0.0.1` within 4s) before marking the managed Python bridge live.
- System tray integration interface (`update_tray_status`, `get_tray_status` accepting typed `TrayStateSnapshot`).
- Graceful shutdown command (`stop_local_bridge` -> authenticated `POST /v1/shutdown`, bounded wait, fallback kill) wired to both `WindowEvent::Destroyed` and `RunEvent::ExitRequested` / `RunEvent::Exit`.
- Live heartbeat with bounded exponential backoff reconnection (`connected` / `reconnecting` / `disconnected`).

## 5. Dependency Advisory Resolution
- **Before**: 5 dev-only advisories (`vitest`, `@vitest/mocker`, `tinypool`, `jsdom`, `parse5`); 0 runtime advisories.
- **Action**: Upgraded dev dependencies `vitest` to `^4.1.12` and `jsdom` to `^31.3.0`.
- **After**: `npm audit` reports **0 vulnerabilities** across all 172 packages (runtime and dev), with zero breaking changes.
- Note: `cargo-audit` is not installed locally; Rust crate advisories remain unchecked.

## 6. Build & Test Results

| Check | Command | Result |
|---|---|---|
| Bridge unit/security tests | `PYTHONPATH=. python3 -m unittest discover -s jarvis_desktop_bridge/tests -v` | **13/13 PASS** (7.23s) |
| Frontend typecheck | `npm run typecheck` | **PASS** (0 errors) |
| Frontend integration tests | `npm test` (Vitest 4.1.12) | **14/14 PASS** (6.53s) |
| Vite production build | `npm run build` | **PASS** (1.18s; `361.73 kB` JS / `102.13 kB` gzip) |
| Rust host check | `cargo check --manifest-path src-tauri/Cargo.toml` | **PASS** |
| Native macOS bundle build | `npm run tauri build -- --bundles app` | **PASS** (`3m 22s`) → `JARVIS.app` (**9.75 MiB**, `Mach-O 64-bit arm64`) |
| Bundle & bridge smoke test | `PYTHONPATH=. python3 desktop/scripts/smoke_test_macos_bundle.py` | **PASS** (`health_ok`, `unauth_rejected_401`, `7` preflight checks, `graceful_shutdown_ok`) |

## 7. Installation Instructions (macOS Apple Silicon)

```bash
# Build native .app from source
cd desktop
npm ci
npm run tauri build -- --bundles app

# Smoke-test built bundle & loopback bridge
cd ..
PYTHONPATH=. python3 desktop/scripts/smoke_test_macos_bundle.py

# Install locally (optional; ad-hoc unsigned build)
cp -R desktop/src-tauri/target/release/bundle/macos/JARVIS.app /Applications/
```

To run with the live local Python bridge in a separate terminal:
```bash
PYTHONPATH=. python3 jarvis_desktop_bridge/server.py --host 127.0.0.1 --port 8765
```
Paste the printed ephemeral session token into **Settings → Live local Python bridge**.

## 8. Remaining Limitations
- **Unsigned macOS bundle**: Built locally without Apple Developer signing/notarization (`signingIdentity` unconfigured).
- **Tray OS chrome**: Typed `TrayStateSnapshot` interface and Tauri commands are implemented; native macOS menu-bar icon rendering (`tray-icon` Cargo feature) is not yet enabled.
- **Voice worker integration**: `/v1/voice/status` exposes the shared contract; live local mic capture/STT still lives on the separate `feature/voice-desktop-services` branch pending merge coordination.
- **OpenCode/AGY execution**: Bridge reports unprobed/unconnected agent engines honestly until E01/E02/E06 gates pass.
- **Rust advisories**: `cargo-audit` is not installed in this environment.
- **Minor visual polish leftovers**: Permissions SHA-256 metadata field spans 1 column instead of 2; Wizard step 1 label wraps to 2 lines at `1280px`.
