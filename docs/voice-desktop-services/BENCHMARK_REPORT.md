# Hardware Evaluation & Benchmark Report — Voice & Desktop Services

Date: 2026-12-28 | Branch: `feature/voice-desktop-services` (based on `v1.1` @ `fe69875`)

> **Truthfulness note**: Fake-provider benchmarks measure Python orchestration overhead
> ONLY and do **not** prove real hardware microphone or STT accuracy. Real hardware
> smoke tests are reported separately below.

## 1. Target Hardware Profile (Measured)

| Property | Measured Value |
|---|---|
| OS | macOS 27.0 (`26A428`) |
| Architecture | `arm64` (Apple Silicon) |
| CPU | Apple M1 (8 cores) |
| Total RAM | 8192 MB (8 GB) |
| Available RAM at run time | 1161 MB |
| GPU | Apple Silicon unified GPU (Metal supported) |
| Python | 3.15.2 (Homebrew) |
| Installed local binaries | `whisper-cli` (1.9.6), `ffmpeg` (9.0.2), `say`, `afplay`, `osascript`, `opencode`, `uv` |
| Absent binaries | `arecord`, `paplay`, `espeak-ng`, `piper`, `notify-send` |

### Detected Audio Hardware
- **Inputs**:
  - `External Microphone` (`avfoundation:1`, 1 ch, 48 kHz, default, physical)
  - `MacBook Pro Microphone` (`avfoundation:2`, 1 ch, 48 kHz, physical)
  - `Microsoft Teams Audio` (`avfoundation:0`, 1 ch, 48 kHz, virtual)
- **Outputs**:
  - `External Headphones` (`coreaudio:out:External Headphones`, 2 ch, 48 kHz, default, physical)
  - `MacBook Pro Speakers` (`coreaudio:out:MacBook Pro Speakers`, 2 ch, 48 kHz, physical)
  - `Microsoft Teams Audio` (`coreaudio:out:Microsoft Teams Audio`, 1 ch, 48 kHz, virtual)

## 2. Local STT Backend Evaluation

| Backend | Installed | Recommended on M1 8GB | Model Recommendation | English | Tamil | Tanglish | License |
|---|---|---|---|---|---|---|---|
| `whisper.cpp` (`whisper-cli`) | **Yes** (1.9.6) | **Yes (Primary)** | `base.en` (~142 MB, ~388 MB RAM) or `small` (~466 MB, ~852 MB RAM) for multilingual | Strong candidate (unbenchmarked) | Moderate candidate (`small`+; avoid `*.en`/`tiny`) | Unverified — script switching requires review gate | MIT |
| `faster-whisper` (CTranslate2) | No | No (best on Linux/Windows x86_64 Py 3.10–3.13) | `base` int8 | Strong candidate | Moderate candidate | Unverified | MIT |
| `sherpa-onnx` | No | No (deferred future streaming option) | `streaming-zipformer-en` | Candidate | Limited | Unverified | Apache-2.0 (verify model) |

**Why `whisper.cpp` is preferred on this host**:
- Already installed natively for ARM64 with Apple Metal support.
- Zero Python C-extension/wheel issues on Python 3.15.2.
- Smaller memory footprint suited for an 8 GB unified-memory MacBook Pro.

## 3. Measured Benchmarks

Command: `PYTHONPATH=. python3 jarvis_voice_services/benchmarks/run_benchmarks.py`

### A. Real Hardware & OS Tool Measurements
| Measurement | Iterations | p50 | p95 | Notes |
|---|---|---|---|---|
| Audio device discovery (`system_profiler` + `ffmpeg`) | 1 | `1070.74 ms` | — | Cached after first scan |
| macOS `say` TTS synthesis (`Aman`, `en_IN`, 180 WPM) | 5 | `1199.88 ms` | `2491.82 ms` | 63,710 bytes AIFF generated locally; 72 voices detected (`Aman`/`Tara` `en_IN`, `Vani` `ta_IN`) |
| macOS `say` Tamil TTS smoke (`Vani`, `ta_IN`, `'வணக்கம், நான் ஜார்விஸ்.'`) | 1 | `1573.43 ms` | — | 90,164 bytes AIFF generated locally; no playback error |
| `JarvisCoreBackendAdapter` (`cli_deterministic` fallback) | 1 each | `0.07 ms` (`TIME`), `0.13 ms` (`DELETE` denied R3) | — | Zero external API calls |
| `whisper.cpp` real STT round-trip | 0 | **NOT TESTED** | — | Binary present (`1.9.6`), but no GGML model file downloaded on host yet (`~/.jarvis/models/ggml-base.bin` missing) |

### B. Software / Fake-Provider Benchmarks (NOT Hardware Proof)
| Measurement | Iterations | p50 | p95 | Mean | Max |
|---|---|---|---|---|---|
| Pure-Python `EnergyVAD` (100 ms 16 kHz PCM chunk) | 100 | `0.053 ms` | `0.146 ms` | `0.059 ms` | `0.352 ms` |
| Full `VoicePipelineOrchestrator` overhead (fake capture/STT/TTS/backend) | 25 | `0.440 ms` | `1.170 ms` | `0.604 ms` | — |

## 4. Known Limitations & Evidence Gaps
1. **No GGML Whisper model downloaded**: Real `whisper-cli` transcription accuracy, WER/CER, and p95 latency (PRD NFR-06 target <= 3 s) remain **unmeasured** until the owner downloads a model (`ggml-base.en.bin` or `ggml-small.bin`).
2. **Live microphone capture not executed**: macOS TCC microphone permission prompt was intentionally NOT triggered unattended (`permission_state = undetermined`). Owner must consent to a live push-to-talk smoke test.
3. **Tamil & Tanglish STT unbenchmarked**: PRD requires 20 labeled utterances per language group before claiming support. Currently marked `experimental_unbenchmarked`.
4. **Low free RAM headroom observed**: Only 1161 MB was free during benchmarking on this 8 GB host; prefer `tiny.en` or `base.en` and avoid keeping large models resident alongside heavy desktop apps.
5. **Cross-platform Linux/Windows paths**: Native Linux (`arecord`/`espeak-ng`/`notify-send`) and Windows code paths are implemented via clean abstractions but were **not executed** on Linux/Windows hardware.
6. **Global hotkeys native hook**: Conflict detection, normalization, and broker enforcement are implemented and tested; live OS-wide key hooking requires optional `pynput` or Tauri's native `globalShortcut` plugin consuming `GlobalHotkeyService.trigger()`.
