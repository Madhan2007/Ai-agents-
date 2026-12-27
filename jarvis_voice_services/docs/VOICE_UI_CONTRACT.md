# JARVIS Voice & Desktop Services — UI Integration Contract

Version: `0.2.0` (Phase 2 — Apple M1 / 8 GB RAM Real Hardware Baseline)  
Branch: `feature/voice-desktop-services`  
Audience: Desktop UI Agent (`feature/desktop-ui` / Tauri + React + TypeScript)

This document defines the exact, typed, local-only contracts that the desktop UI consumes from `jarvis_voice_services`. No cloud/paid speech APIs, camera, or video inputs are permitted.

---

## 1. Voice Pipeline State Machine

`VoicePipelineOrchestrator` emits `VoiceSessionEvent` objects to subscribers registered via `add_listener(callback)`.

| State | Meaning | Allowed UI Actions | Mic Indicator |
|---|---|---|---|
| `IDLE` | Ready; no active capture or playback | Start Push-to-Talk, Send Typed Input | Off |
| `LISTENING` | Local microphone stream open (`avfoundation` / `sounddevice`) | Release/Stop, Cancel (`Ctrl+Shift+X`) | **ON (visible indicator required)** |
| `TRANSCRIBING` | Local `whisper-cli` running on transient WAV | Cancel | Off |
| `PROCESSING` | Verified transcript dispatched to JARVIS Core | Cancel | Off |
| `SPEAKING` | Local TTS playing (`say` / `afplay`) | Interrupt/Stop TTS, Mute | Off (mic suspended to prevent feedback) |
| `CANCELLED` | User or system cancelled active turn | Start new turn | Off |
| `ERROR` | Device, permission, model, or TTS error | Show actionable error + **Typed Fallback** | Off |

### Event Payload (`VoiceSessionEvent.to_dict()`)
```json
{
  "session_id": "voice-...",
  "state": "LISTENING",
  "previous_state": "IDLE",
  "timestamp": "2026-12-27T19:15:00Z",
  "reason": "push_to_talk_start",
  "transcript": null,
  "error_code": null
}
```

### Invariants
1. **Single active turn:** Overlapping voice sessions return `error_code: "SESSION_BUSY"`.
2. **Feedback loop prevention:** Microphone capture is suspended while `state === "SPEAKING"`, plus a configurable `feedback_cooldown_ms` after TTS stops.
3. **Zero raw audio persistence:** Transient WAV files live inside `tempfile.TemporaryDirectory` and are deleted immediately on completion, cancellation, or error.
4. **Review gate:** When `transcript.needs_review === true` (confidence below threshold, or code-switched Tanglish), the UI **must** display the editable transcript for user confirmation before dispatching.
5. **Authorization boundary:** A voice transcript is **never** proof of identity or permission for R2/R3 destructive actions. Always require explicit UI approval bound to exact action/target/args/expiry.

---

## 2. Typed Diagnostics Snapshot (`DiagnosticsService.collect_snapshot()`)

Safe to display directly in Settings, Status, and Setup Wizard — contains zero secrets or raw audio.

```json
{
  "generated_at": "ISO-8601 UTC",
  "hardware": {
    "os_name": "Darwin",
    "arch": "arm64",
    "cpu_brand": "Apple M1",
    "ram_total_mb": 8192,
    "is_apple_silicon": true,
    "available_binaries": { "whisper-cli": true, "ffmpeg": true, "say": true }
  },
  "voice_availability": {
    "voice_enabled": true,
    "input_available": true,
    "stt_available": true,
    "tts_available": true,
    "permission_state": "granted",
    "active_stt_backend": "whisper_cpp",
    "active_tts_backend": "macos_say",
    "default_input_device": "External Microphone",
    "default_output_device": "External Headphones",
    "text_fallback_ready": true,
    "blockers": []
  },
  "input_devices": [],
  "output_devices": [],
  "tts_voices": [],
  "models": [],
  "services": []
}
```

### Device Switching
- Select input device by passing `device_id` (e.g., `"avfoundation:1"` for `External Microphone`, `"avfoundation:2"` for `MacBook Pro Microphone`).
- Avoid virtual loopback devices (flagged `is_virtual: true`, e.g., `Microsoft Teams Audio` at `avfoundation:0`) by default.
- Missing explicit `device_id` returns `(None, "Requested input device not found: ...")` instead of silently swapping microphones.

---

## 3. System Tray State (`SystemTrayService.get_state()`)

```json
{
  "voice_state": "IDLE",
  "tooltip": "JARVIS — Ready",
  "microphone_active": false,
  "muted": false,
  "backend_connected": true,
  "menu_items": [
    { "item_id": "ptt", "label": "Push to Talk", "action": "push_to_talk.toggle", "enabled": true },
    { "item_id": "stop", "label": "Stop / Cancel", "action": "voice.stop", "enabled": false },
    { "item_id": "mute", "label": "Mute Voice Output", "action": "voice.toggle_mute", "checked": false },
    { "item_id": "show", "label": "Open JARVIS", "action": "ui.show" },
    { "item_id": "health", "label": "Voice & System Diagnostics", "action": "diagnostics.open" },
    { "item_id": "quit", "label": "Quit JARVIS", "action": "app.quit" }
  ]
}
```

---

## 4. Brokered Desktop Services

All desktop actions pass through `PolicyBrokerProtocol.authorize_and_record(...)` and return an `ActionReceipt`:

| Effect ID | Tier | Scope | Service |
|---|---|---|---|
| `app.open` | `R1` | `registered_app` | `AllowlistedAppLauncher` (allowlist only, `shell=False`) |
| `desktop.notify` | `R1` | `desktop_notification` | `DesktopNotificationService` (escaped AppleScript / `notify-send`) |
| `hotkey.register` | `R1` | `desktop_hotkey` | `GlobalHotkeyService` (canonical modifier normalization + conflict detection) |
| `tray.update` | `R0` | `local_ui` | `SystemTrayService` |
| `system.read` | `R0` | `local` | `DiagnosticsService` |

---

## 5. Error Codes the UI Must Handle Gracefully

| Error Code | Meaning | Required UI Behavior |
|---|---|---|
| `PERMISSION_DENIED` | OS denied microphone access | Show System Settings remediation; keep typed input active |
| `DEVICE_UNAVAILABLE` | Microphone missing or disconnected | Prompt device re-selection; keep typed input active |
| `MODEL_NOT_LOADED` | Local Whisper model missing/corrupt | Link to Setup Wizard model command; never fall back to cloud |
| `NO_SPEECH` | Silence / below VAD noise floor | Return to `IDLE`; brief non-alarming status note |
| `EMPTY_TRANSCRIPT` | Audio captured but no text decoded | Return to `IDLE`; offer retry or typing |
| `CANCELLED` | User stopped capture/STT/TTS | Return to `IDLE` cleanly without error toast |
| `SESSION_BUSY` | Overlapping voice turn attempted | Ignore or indicate current turn is still active |
| `MIC_SUSPENDED_DURING_TTS` | Mic blocked while speaker active | Show speaking state; offer **Stop audio** button |

---

## 6. Excluded Modalities (Enforced in Config & UI)
- `image`, `camera`, `video`, `visual-screen` — rejected by configuration validation.
- Paid cloud STT/TTS APIs — rejected by configuration validation.
