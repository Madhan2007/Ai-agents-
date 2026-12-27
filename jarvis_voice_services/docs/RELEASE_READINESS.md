# JARVIS Voice Services — Release Readiness Guide

Version: `1.0` | Branch: `feature/voice-desktop-services`  
Target Baseline: Apple M1, 8 GB RAM, macOS 27.0, Python `3.15.2`

---

## 1. Installation (macOS)

Run the reproducible local setup script from the repository root:

```bash
bash jarvis_voice_services/scripts/setup_macos_voice.sh
```

Options:
- `--with-tiny-en` — also download `ggml-tiny.en.bin` (74.1 MB, English-only).
- `--skip-mic-probe` — skip the 0.1 s transient microphone permission check.

What it installs/verifies:
- `whisper-cpp` (`whisper-cli` native ARM64 + Metal) via Homebrew
- `ffmpeg` (audio-only `avfoundation` capture, `-vn`) via Homebrew
- `ggml-base.bin` (**recommended default** for Apple M1 / 8 GB RAM, 141.1 MB, SHA-256 verified) in `~/.jarvis/models/`

---

## 2. First-Launch Microphone Permission Guidance

1. Open **System Settings → Privacy & Security → Microphone**.
2. Enable access for your Terminal or JARVIS Desktop app.
3. Prefer a **physical microphone** (e.g., `External Microphone` at `avfoundation:1` or `MacBook Pro Microphone` at `avfoundation:2`). Virtual loopback devices (e.g., `Microsoft Teams Audio` at `avfoundation:0`) are skipped by default because they can hang probes.
4. Typed input remains fully functional if permission is denied.

---

## 3. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Local model file not found for 'base'` | Model not downloaded | Run `bash jarvis_voice_services/scripts/setup_macos_voice.sh` |
| `SHA-256 mismatch` / `size_mismatch` | Interrupted or corrupt download | Re-run `setup_macos_voice.sh`; it replaces mismatched files automatically |
| `ffmpeg binary not found` | Missing capture dependency | `brew install ffmpeg` |
| `whisper-cli binary not found` | Missing STT runtime | `brew install whisper-cpp` |
| `PERMISSION_DENIED` | macOS TCC denied mic access | Enable in System Settings → Privacy & Security → Microphone |
| `DEVICE_UNAVAILABLE` | Requested mic disconnected | Refresh audio devices and select an active physical input |
| Virtual device timeout | Probing `Microsoft Teams Audio` (`:0`) | Omit `device_id` (auto-selects physical default) or specify `:1` / `:2` |
| High RAM pressure on 8 GB M1 | Large model or other heavy apps | Keep default `ggml-base.bin` (~402 MB peak RSS, released after each utterance) |

---

## 4. Model Licensing & Provenance

| Component | Source | License | Local-Only |
|---|---|---|---|
| `whisper.cpp` (`whisper-cli`) | Homebrew / `ggerganov/whisper.cpp` | MIT | Yes |
| `ggml-base.bin` (147,951,465 bytes) | `https://huggingface.co/ggerganov/whisper.cpp` | MIT (OpenAI Whisper weights) | Yes |
| `ggml-tiny.en.bin` (77,704,715 bytes) | `https://huggingface.co/ggerganov/whisper.cpp` | MIT (OpenAI Whisper weights) | Yes |
| macOS `say` voices (`Aman`, `Rishi`, `Samantha`, `Vani`) | Apple macOS built-in | Apple OS system voice (do not redistribute binaries) | Yes |

Verified SHA-256 checksums:
- `ggml-base.bin`: `60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe`
- `ggml-tiny.en.bin`: `921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f`

---

## 5. Known Limitations & Owner-Dependent Blockers

1. **Human speech benchmark pending:** [human_corpus_template.json](../benchmarks/human_corpus_template.json) defines 60 labeled utterances (20 English, 20 Tamil, 20 Tanglish) with **zero fabricated measurements**. Run:
   ```bash
   PYTHONPATH=. python3 jarvis_voice_services/scripts/guided_human_benchmark.py --group all --model base
   ```
2. **Tamil & Tanglish accuracy:** Phase 2 TTS-roundtrip benchmarks showed high WER on Tamil (`0.625`) and Tanglish (`0.821`) with `ggml-base.bin`. Transcript confirmation is now **automatically required** (`needs_review=True`) for Tamil, Tanglish, and auto-detected speech.
3. **8 GB RAM constraint:** Avoid loading `small`/`medium` continuously in memory; `whisper-cli` runs per utterance so memory frees immediately.
4. **No paid/cloud fallback:** Cloud STT/TTS, camera, image, video, and screen capture remain strictly excluded.
5. **Upstream integration test:** `jarvis/tests/test_integration.py` belongs to OpenCode and remains untouched.
