# Installation & Setup Guide — JARVIS Voice & Desktop Services

## 1. Requirements

- **Python**: 3.10+ (tested on Python 3.15.2 macOS ARM64). Core package uses **zero mandatory third-party dependencies**.
- **Audio capture**: `ffmpeg` (recommended on macOS/Linux/Windows) or optional `sounddevice`.
- **Local STT**:
  - **Recommended on Apple Silicon / Python 3.14+**: `whisper.cpp` (`whisper-cli`) + GGML model file.
  - **Optional on Python 3.10–3.13 (Linux/Windows/macOS)**: `faster-whisper` (CTranslate2 CPU `int8`).
- **Local TTS**:
  - **macOS**: built-in `say` and `afplay` (no install needed).
  - **Linux**: `espeak-ng` (or `piper` with a license-checked voice model).
- **Desktop notifications**: built-in `osascript` (macOS) or `notify-send` (Linux).

## 2. macOS (Apple Silicon) Setup

```bash
# Install native tools (no paid cloud SDKs)
brew install ffmpeg whisper-cpp

# Create model directory
mkdir -p ~/.jarvis/models

# Download an English-only model (MIT license, ~142 MB, recommended for 8 GB RAM)
curl -L -o ~/.jarvis/models/ggml-base.en.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin

# Optional: multilingual model if evaluating Tamil/Tanglish (~466 MB)
# curl -L -o ~/.jarvis/models/ggml-small.bin \
#   https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
```

### Microphone Permission (macOS)
1. Open **System Settings → Privacy & Security → Microphone**.
2. Enable access for your Terminal (or JARVIS Desktop app once packaged).
3. Diagnostics checks permission safely without recording or storing audio.

## 3. Optional `faster-whisper` Environment (Python 3.10–3.13)

On Python 3.15, prebuilt wheels for `ctranslate2`/`av` may not be published yet.
If you want to evaluate `faster-whisper`, use a dedicated Python 3.12 virtual environment via `uv`:

```bash
uv venv --python 3.12 .venv-fw
uv pip install --python .venv-fw/bin/python faster-whisper
```

## 4. Configuration

Copy the example config:

```bash
mkdir -p ~/.jarvis
cp jarvis_voice_services/examples/voice_config.example.toml ~/.jarvis/voice_config.toml
```

Or use `voice_config.example.json` on Python 3.10.

Key safe defaults enforced by `validate_config()`:
- `audio.persist_raw_audio = false`
- `stt.allow_remote_fallback = false`
- `tts.allow_remote_fallback = false`
- `orchestrator.activation_mode = "push_to_talk"`
- `orchestrator.enabled = false` (enable once mic permission and model are verified)

## 5. Running Automated Tests

All automated tests use deterministic fake providers and require zero network access:

```bash
PYTHONPATH=. python3 -m unittest discover -s jarvis_voice_services/tests -v
```

Verify existing JARVIS core integration tests remain green:

```bash
PYTHONPATH=. python3 jarvis/tests/test_integration.py
```

## 6. Running Local Diagnostics & Benchmarks

```bash
PYTHONPATH=. python3 jarvis_voice_services/benchmarks/run_benchmarks.py
```

This prints a secret-free JSON report with detected hardware, compatibility checks,
audio devices, voice inventory, VAD latency, fake-pipeline orchestration overhead,
real macOS `say` synthesis latency, and (when a GGML model is installed) real
`whisper-cli` round-trip transcription latency.
