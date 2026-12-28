# JARVIS Desktop Application

Single-user, local-first desktop UI built using **Tauri v2**, **React 19**, **TypeScript**, and **Tailwind CSS v4**.

> **Status:** Real local Python backend (`../jarvis_desktop_bridge/server.py`) is the **default** mode with **no silent fallback to test fixtures** and **no automatic paid API fallback**. In Tauri native launches, the desktop shell automatically attaches to or starts the managed loopback bridge with an ephemeral session token. In browser-only dev/preview sessions, start the bridge separately and paste its session token in **Settings**, or explicitly opt in to Test Fixtures for simulated UI review.

## Toolchain Feasibility Verified
- Node.js `v26.13.1`, npm `11.20.0`
- Rust `1.99.1`, Cargo `1.99.1`
- Apple Clang `21.0.0` (`arm64-apple-darwin`)
- Python `3.15.2` (zero external Python dependencies for the bridge)

## Security & Scope Boundaries
- **Text and local audio only** — no image, camera, video, or visual-screen input anywhere in the app.
- **No arbitrary shell access** — Tauri capability file (`src-tauri/capabilities/default.json`) grants only `core:default`.
- **Loopback-only IPC** — Python bridge refuses non-loopback bind hosts (`127.0.0.1` / `localhost`), verifies `Host` and `Origin` headers, and requires `X-Jarvis-Token` with constant-time comparison.
- **Paid overage protection** — locked at `$0.00` unless explicit owner consent is provided.
- **Secret redaction** — API key patterns are stripped from chat inputs, memories, and audit logs before storage or display.
- **Test fixtures transparency** — Test Fixtures are opt-in only (never a silent fallback); whenever explicitly selected, a persistent banner labels all data as simulated test fixtures.

## Included Views (12)
1. AI chat workspace (`ChatView.tsx`)
2. Voice interaction & push-to-talk (`VoiceView.tsx`)
3. Live task execution progress (`ActiveTaskView.tsx`)
4. Task history (`TaskHistoryView.tsx`)
5. Personal memory management (`MemoryView.tsx`)
6. Application permission requests (`PermissionsView.tsx`)
7. OpenCode & AGY engine status (`EnginesView.tsx`)
8. Groq, OpenRouter & Gemini quota monitoring (`QuotaView.tsx`)
9. Application settings (`SettingsView.tsx`)
10. Activity logs (`LogsView.tsx`)
11. Initial configuration wizard (`WizardView.tsx`)
12. Emergency stop & cancellation controls (`EmergencyStopModal.tsx` + top-bar button, `Ctrl/Cmd+Shift+X`)

## Commands

```bash
# Install dependencies
cd desktop && npm install

# Run web dev server (with Test Fixtures or external loopback bridge)
npm run dev

# Type-check, build, and run Vitest tests
npm run typecheck
npm run build
npm test

# Run Tauri native desktop shell
npm run tauri:dev

# Run Rust check inside src-tauri/
cd src-tauri && cargo check
```

## Optional Live Local Bridge
From the repository root:

```bash
PYTHONPATH=. python3 jarvis_desktop_bridge/server.py --host 127.0.0.1 --port 8765
```

Copy the printed ephemeral session token into **Settings → Python backend bridge**, select **Live local Python bridge**, and click **Apply connection**.

To run bridge unit tests:

```bash
PYTHONPATH=. python3 -m unittest discover -s jarvis_desktop_bridge/tests -v
```
