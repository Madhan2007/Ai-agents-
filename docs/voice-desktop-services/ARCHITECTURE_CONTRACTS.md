# JARVIS Voice Intelligence & Desktop Services — Architecture & Integration Contracts

Version 0.1 | Branch: `feature/voice-desktop-services` (based on `v1.1` @ `fe69875`)

## 1. Scope & Module Boundaries

All voice pipeline and desktop service modules live in a standalone sibling package:
`jarvis_voice_services/`

This mirrors the repository's existing sibling-package convention (`jarvis_desktop_bridge/`)
and leaves **zero modifications** in:
- OpenCode's core backend (`jarvis/`)
- The Desktop UI agent's workspace (`desktop/`, `jarvis_desktop_bridge/`)

### Excluded Inputs (Non-Negotiable)
- Camera, image, video, and visual-screen capture are excluded and explicitly rejected by config validation.
- Paid cloud STT/TTS providers and automatic remote fallback are rejected by config validation.
- Raw microphone audio is never persisted by default (`audio.persist_raw_audio = false`).
- Arbitrary shell execution is forbidden (`subprocess` uses argv lists with `shell=False` only).

## 2. Package Map

| Module | Responsibility | Key Exports |
|---|---|---|
| `contracts.py` | Shared DTOs, enums, and `Protocol` ports | `VoiceSessionState`, `AudioDevice`, `TranscriptResult`, `TTSRequest`, `TTSResult`, `CoreRequest`, `CoreResponse`, `DiagnosticsSnapshot`, `ActionReceipt` |
| `config.py` | TOML/JSON loader and strict P0 validator | `VoiceDesktopConfig`, `load_config`, `validate_config`, `save_config_json` |
| `audio/` | Device detection, mic permission inspection, energy VAD/noise gate, push-to-talk capture, interruptible playback | `AudioDeviceManager`, `EnergyVAD`, `FFmpegAudioCapture`, `SoundDeviceAudioCapture`, `FakeAudioCapture`, `NativeAudioPlayback`, `check_microphone_permission` |
| `stt/` | Local STT adapters (`whisper.cpp`, optional `faster-whisper`, `fake`), model catalog, WER/CER evaluator | `WhisperCppProvider`, `FasterWhisperProvider`, `FakeSTTProvider`, `get_model_setup_statuses`, `evaluate_stt_options`, `evaluate_tamil_tanglish_readiness` |
| `tts/` | Local TTS adapters (macOS `say`, `espeak-ng`/`piper`, `fake`) and priority speech queue | `MacOSSayTTSProvider`, `GenericOSTTSProvider`, `FakeTTSProvider`, `SpeechQueueManager` |
| `orchestrator/` | Voice session state machine, Core backend adapter, full pipeline orchestrator | `VoiceStateMachine`, `VoicePipelineOrchestrator`, `JarvisCoreBackendAdapter`, `FakeCoreBackend` |
| `desktop/` | OS/hardware detection, policy broker client, allowlisted launcher, notifications, tray state, hotkeys, lifecycle | `detect_hardware_profile`, `JarvisPolicyBrokerClient`, `AllowlistedAppLauncher`, `DesktopNotificationService`, `SystemTrayService`, `GlobalHotkeyService`, `AppLifecycleManager` |
| `diagnostics/` | Unified typed diagnostics facade for UI & CLI `doctor` | `DiagnosticsService` |

## 3. Core Backend Integration Contract (for OpenCode)

The voice pipeline communicates with JARVIS Core exclusively via `CoreBackendProtocol`:

```python
class CoreBackendProtocol(Protocol):
    async def process_request(self, request: CoreRequest) -> CoreResponse: ...
    def get_status(self) -> Dict[str, Any]: ...
```

`JarvisCoreBackendAdapter` integrates with `jarvis.application.orchestrator.JARVISOrchestratorG4`
when available, and safely falls back to deterministic local command matching from `jarvis.cli`
if the orchestrator constructor cannot be initialized on a given branch.

### Action Security Contract (Policy Broker)
Every desktop action (`app.open`, `desktop.notify`, `hotkey.register`) routes through
`PolicyBrokerProtocol.authorize_and_record(...)`, returning an `ActionReceipt`:
- Unknown effects -> `DENIED` (deny-by-default).
- Scope mismatch -> `DENIED`.
- Ceiling exceeded or tier `R3` -> `DENIED` for non-read actions.
- R2 effects require a valid one-time grant consumed atomically via `jarvis.security.policy_broker.ApprovalManager`.

## 4. UI Integration Contract (for Desktop UI Agent)

All UI-facing payloads expose `.to_dict()` returning strictly JSON-serializable, secret-free dicts:

### Voice Session States
`idle` -> `listening` -> `transcribing` -> `processing` -> `speaking` -> `idle`
Any active state may transition to `cancelled` or `error`.

Subscribe via:
```python
orchestrator.add_listener(tray_service.on_voice_event)
orchestrator.add_listener(lambda event: emit_to_ui(event.to_dict()))
```

### Diagnostics Snapshot
```python
snapshot = diagnostics_service.collect_snapshot(probe_microphone=False)
payload = snapshot.to_dict()
```

Top-level JSON keys:
- `generated_at`
- `hardware` (`os_name`, `os_version`, `machine_arch`, `cpu_model`, `cpu_cores`, `ram_total_mb`, `ram_available_mb`, `python_version`, `is_apple_silicon`, `gpu_summary`, `available_binaries`)
- `compatibility` (list of `{component, compatible, status, summary, recommendation}`)
- `voice_availability` (`voice_enabled`, `input_available`, `stt_available`, `tts_available`, `permission_state`, `active_stt_backend`, `active_tts_backend`, `default_input_device`, `default_output_device`, `text_fallback_ready`, `blockers`)
- `input_devices`, `output_devices`
- `tts_voices`
- `models` (install status, size, setup command, license, languages)
- `services` (per-service health)
- `excluded_inputs` (`["camera", "image", "video", "screen_capture"]`)

### Tray State Snapshot
`SystemTrayService.get_state().to_dict()` exposes `voice_state`, `tooltip`,
`microphone_active`, `muted`, `backend_connected`, and `menu_items` so the Tauri
shell can render the native tray without Python GUI dependencies.

### Concurrency & Privacy Guarantees
- Blocking capture, STT, and TTS calls run on worker threads via `asyncio.to_thread(...)` so Stop/Cancel never blocks the event loop.
- Non-blocking session lock prevents overlapping audio sessions (`SESSION_BUSY`).
- Microphone capture is suspended while TTS plays, with a configurable post-TTS cooldown (`feedback_cooldown_ms`).
- Transient PCM buffers are cleared immediately after transcription and never persisted by default.
