# JARVIS Voice Services — Phase 2 Real Hardware Benchmark Report

Date: 2026-12-28  
Branch: `feature/voice-desktop-services` (base commit `3c8c2f9`)  
Scope: Local-only speech processing (`whisper.cpp` + macOS `say` + `ffmpeg`). No paid speech APIs, camera, or video.

> **Important measurement caveat:** English, Tamil, and Tanglish WER/CER figures below were measured on **local macOS `say` TTS-roundtrip utterances** (`en_IN` Aman/Rishi, `en_US` Samantha, `ta_IN` Vani), **not** live human microphone recordings. Per PRD (`docs/technical-design/voice-ux.md`), human recordings (>= 20 utterances per language across quiet/noisy conditions) are still required before claiming production speech accuracy.

---

## 1. Verified Hardware & Runtime Environment

| Property | Observed Value |
|---|---|
| Host | Apple M1 (8 cores, `arm64`, Apple Metal unified GPU) |
| Memory | 8 GB total (`8192 MB`), `~1149 MB` free at benchmark start |
| OS | macOS 27.0 (`26A428`) |
| Python | `3.15.2` (`/opt/homebrew/bin/python3`) |
| STT Runtime | `whisper-cli` (`whisper.cpp 1.9.6`, native ARM64 + Metal) |
| Audio Capture | `ffmpeg` (`avfoundation`, audio-only `:<index>`, `-vn`) |
| TTS Runtime | macOS `say` (`en_US` Samantha, `en_IN` Aman/Rishi/Tara, `ta_IN` Vani) |
| Detected Input Devices | `External Microphone` (`avfoundation:1`, default, physical), `MacBook Pro Microphone` (`avfoundation:2`, physical), `Microsoft Teams Audio` (`avfoundation:0`, virtual) |
| Detected Output Devices | `External Headphones` (default, physical), `MacBook Pro Speakers` (physical), `Microsoft Teams Audio` (virtual) |
| Mic Permission Probe | `GRANTED` (after fixing virtual `:0` timeout bug) |

### Local Models Downloaded (NOT committed to Git)
Stored in `~/.jarvis/models/` from the official `ggerganov/whisper.cpp` Hugging Face distribution (MIT license):
- `ggml-tiny.en.bin` — **74.1 MB** (English-only)
- `ggml-base.bin` — **141.1 MB** (multilingual: English, Tamil, etc.)

*(Model files are excluded from Git and downloaded per machine.)*

---

## 2. Model Comparison (Apple M1, 4 CPU Threads + Metal)

| Model | Disk | Peak RSS | Language (n) | Avg WER | Avg CER | Avg Latency | Avg RTF |
|---|---|---|---|---|---|---|---|
| `tiny.en` | 74.1 MB | **264.91 MB** | English (`en`, n=6) | `0.1250` | `0.0435` | `618.06 ms` | `0.444` |
| `base` | 141.1 MB | **402.48 MB** | English (`en`, n=6) | **`0.0000`** | **`0.0000`** | **`462.06 ms`** | **`0.305`** |
| `base` | 141.1 MB | 402.48 MB | Tamil (`ta`, n=4) | `0.6250` | `0.1635` | `395.50 ms` | `0.436` |
| `base` | 141.1 MB | 402.48 MB | Tanglish (`tg`, n=4) | `0.8208` | `0.4649` | `515.58 ms` | `0.379` |

**Recommendation for Apple M1 / 8 GB RAM:**
- Use **`ggml-base.bin` (141 MB, ~402 MB peak RSS)** as the default local model. It achieved 0.00 WER on the English command set, faster average latency than `tiny.en` on warmed runs, and fits comfortably alongside macOS and desktop UI (~1.1 GB free RAM at benchmark time).
- Do **not** recommend `small` (~852 MB RAM) or `medium` as default on 8 GB hosts under heavy memory pressure unless the user explicitly opts in for Tamil evaluation.

### Notable Per-Utterance Results (`ggml-base.bin`)
- **English (`en_IN` / `en_US`):** 6/6 exact normalized matches (`"What time is it?"`, `"Check System status."`, `"Remember to review the security report."`, `"Open Visual Studio Code."`, `"Cancel the current task."`, `"Do not delete any project files."`).
- **Tamil (`ta_IN`, Vani):**
  - `ta_01`: `"வணக்கம்"` → `"வணக்கம்"` (`WER 0.0`, conf `0.6912`, `needs_review=False`)
  - `ta_02`: `"நேரம் என்ன"` → `"நேடம் என்ன?"` (`CER 0.10`, conf `0.6091`, **`needs_review=True`**)
  - `ta_03`: `"நன்றி"` → `"நண்டி"` (`CER 0.40`, conf `0.6219`, **`needs_review=True`**)
  - `ta_04`: `"உதவி வேண்டும்"` → `"உதவی வெண்டும்"` (`CER 0.15`, mixed-script artifact, conf `0.6095`, **`needs_review=True`**)
- **Tanglish (code-switched):**
  - `tg_01`: `"what is the time enna"` → `"What is the time inner?"` (`CER 0.14`)
  - `tg_02`: `"status check pannu"` → `"status check panu."` (`CER 0.06`)
  - `tg_03`: `"indha note save pannu"` → `"inta node save panu."` (`CER 0.19`)
  - `tg_04`: `"stop pannu please"` → `"the second the kitchen the flea."` (`WER 2.00`, **`needs_review=True`**)

All Tamil errors and the severe Tanglish hallucination were caught by the confidence review gate (`< 0.65`).

---

## 3. Noise, Silence, and Hardware Edge-Case Verification

| Check | Result | Measured Detail |
|---|---|---|
| Background noise (`en_01` + white noise amp `0.03`) | **PASS** | `tiny.en`: WER `0.0` (`283.8 ms`); `base`: WER `0.0` (`341.37 ms`) |
| Pure silence (1 s zero PCM) | **PASS** | Both models returned `[BLANK_AUDIO]` (`tiny.en`: `404.89 ms`, `base`: `371.8 ms`) |
| Live microphone capture (`avfoundation:1`) | **PASS** | `16 kHz mono s16le`, `speech_detected=False`, `noise_floor=0.03836`, 0 bytes persisted |
| Mic permission probe (`probe_backend=True`) | **PASS** | `GRANTED` after fixing virtual device `:0` timeout bug |
| Missing/disconnected device (`avfoundation:999`) | **PASS** | Returns `(None, "Requested input device not found: avfoundation:999")` |
| Device switching (`:1` ↔ `:2`) | **PASS** | Resolves `External Microphone` and `MacBook Pro Microphone` cleanly |
| Missing model loading error | **PASS** | Returns `(False, "Local whisper.cpp model not found ...")` |
| Interruptible TTS (`say` cancelled at `250 ms`) | **PASS** | `cancelled=True`, `error_code=CANCELLED`, stopped in **`253.44 ms`** |
| STT cancellation | **PASS** | `success=False`, `error_code=CANCELLED` |
| End-to-end voice turn (Whisper `tiny.en` + `JarvisCoreBackendAdapter`) | **PASS** | `"What time is it?"` → intent `TIME` → `"The current local time is 12:45 AM."` in **`384.75 ms`** |

---

## 4. Bug Fixed During Real Hardware Integration
- **Virtual microphone hang on macOS:** On this machine, `avfoundation:0` is `Microsoft Teams Audio` (virtual). Calling `check_microphone_permission(probe_backend=True)` with `device_id=None` probed `:0` and timed out after 4.0 s.
- **Fix:** Updated `jarvis_voice_services/audio/permissions.py` and `jarvis_voice_services/diagnostics/service.py` to resolve the OS default **physical** input device (`avfoundation:1` `External Microphone`) when `device_id` is omitted.

---

## 5. Known Limitations
1. **No human-recorded corpus yet:** Synthetic TTS round-trips validate plumbing and relative model speed, not real-world accents, far-field noise, or spontaneous Tamil/Tanglish speech.
2. **Tamil/Tanglish remain experimental:** Do not execute destructive or high-risk commands directly from Tamil/Tanglish voice transcripts; keep transcript review enabled.
3. **Memory pressure on 8 GB M1:** Only ~1.1 GB RAM was free during testing; keep `whisper-cli` running per utterance (memory freed immediately on exit) and avoid keeping large resident models loaded.
4. **Upstream unsafe integration test not run:** `jarvis/tests/test_integration.py` was intentionally skipped per instructions until OpenCode fixes its temporary-directory handling.

---

## 6. Reproducing This Benchmark
```bash
PYTHONPATH=. python3 jarvis_voice_services/scripts/benchmark_hardware.py tiny.en base
```
