# Final Live Demo, Screenshots & Test Checklist (`integration/jarvis-mvp`)

Use this checklist **after** all parallel agents finish editing and the tree is frozen. Do not fill in any result until you actually run the command or capture the screenshot.

---

## 1. Final Combined-Tree Test Run (`2026-12-28`)

| Suite | Command | Date | Result | Notes |
|---|---|---|---|---|
| Backend (`jarvis/`) | `PYTHONPATH=. python3 -m unittest discover -s jarvis/tests -v` | `2026-12-28` | **PASS** | `11/11 passed (0.063s)` |
| Bridge (`jarvis_desktop_bridge/`) | `PYTHONPATH=. python3 -m unittest discover -s jarvis_desktop_bridge/tests -v` | `2026-12-28` | **PASS** | `29/29 passed (17.663s)` |
| Voice (`jarvis_voice_services/`) | `PYTHONPATH=. python3 -m unittest discover -s jarvis_voice_services/tests -v` | `2026-12-28` | **PASS** | `58/58 passed (1.773s)` |
| Desktop typecheck + Vitest + Vite build | `cd desktop && npm run typecheck && npm test && npm run build` | `2026-12-28` | **PASS** | `tsc` clean, `27/27` Vitest passed, `vite build` `2.30s` |
| Desktop Rust unit tests | `cd desktop/src-tauri && cargo check --offline && cargo test --offline` | `2026-12-28` | **PASS** | `cargo check` clean, `4/4 passed` |
| Native macOS bundle + smoke test | `cd desktop && npm run tauri build -- --bundles app && cd .. && PYTHONPATH=. python3 desktop/scripts/smoke_test_macos_bundle.py` | `2026-12-28` | `PENDING` | Not run in source-only merge |

---

## 2. Live UI Check & Screenshots (`[PLACEHOLDER]`)

Before capturing screenshots, confirm **no API keys, session tokens, or personal data** are visible on screen.

- [ ] Launch app via `cd desktop && npm run tauri:dev` (or built `JARVIS.app`).
- [ ] Verify top bar shows **`Live local bridge`** (no `Test fixtures active` banner).
- [ ] Screenshot 1 — Live Chat connected (`status` / `what time is it` deterministic reply with task ID & elapsed ms).
- [ ] Screenshot 2 — Non-fixed dynamic command (`remember <custom note>` or approved task) showing persistence across refresh.
- [ ] Screenshot 3 — Safety/edge case (e.g., `delete old logs` denied under policy tier R3, or Emergency Stop active banner).
- [ ] Screenshot 4 — Setup Wizard step 1 showing **`Live probe: ...`** with real host checks.
- [ ] Screenshot 5 — Voice view showing real `/v1/voice/status` output and honest note if worker is unattached (or real PTT transcript if wired).
- [ ] Verify clean shutdown: closing the window terminates the managed Python bridge process (no stray `server.py` process left running).

---

## 3. Short Working Demo Script (60–90 seconds) (`[PLACEHOLDER]`)

1. Start JARVIS natively (`npm run tauri:dev` or `JARVIS.app`) — point out automatic loopback bridge startup with ephemeral session token.
2. Send `status` — show deterministic local routing, task ID, and zero external API calls.
3. Send `remember Review final assignment rubric` — open **Memory** view to show saved entry.
4. Send `delete old logs` — show R3 policy denial (safety independent of model output).
5. Trigger **Emergency Stop** (`Ctrl/Cmd + Shift + X`) — show active stop state and blocked dispatch.
6. Record link/path to final video: `[PLACEHOLDER: demo video path/link]`.

---

## 4. Final Pre-Submission Check

- [ ] Replace all `[PLACEHOLDER]` entries in [README.md](README.md) with real observed outputs.
- [ ] Re-check exact line numbers in [source-walkthrough.md](source-walkthrough.md) against the final frozen tree.
- [ ] Confirm zero secrets, `.env` values, or raw ephemeral tokens appear in any screenshot, log, or Markdown file.
- [ ] Write Section 11 (**Student's Own Understanding**) strictly in the student's own words and practice explaining the live code flow.
