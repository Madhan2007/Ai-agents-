#!/usr/bin/env bash
# Reproducible local macOS voice setup for JARVIS (Apple Silicon / Intel).
# - Strictly local: installs zero cloud/paid speech APIs, camera, or video tools.
# - Keeps Whisper Base (ggml-base.bin) as the recommended default for Apple M1 (8 GB RAM).
# - Verifies SHA-256 integrity of downloaded official whisper.cpp GGML models (MIT license).
#
# Usage:
#   bash jarvis_voice_services/scripts/setup_macos_voice.sh [--with-tiny-en] [--skip-mic-probe]

set -euo pipefail

WITH_TINY_EN=0
SKIP_MIC_PROBE=0
for arg in "$@"; do
  case "$arg" in
    --with-tiny-en) WITH_TINY_EN=1 ;;
    --skip-mic-probe) SKIP_MIC_PROBE=1 ;;
    -h|--help)
      echo "Usage: bash $0 [--with-tiny-en] [--skip-mic-probe]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
MODEL_DIR="${HOME}/.jarvis/models"
HF_BASE="https://huggingface.co/ggerganov/whisper.cpp/resolve/main"

# Verified SHA-256 checksums from official ggerganov/whisper.cpp distribution (MIT license).
BASE_SHA256="60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"
TINY_EN_SHA256="921e4cf8686fdd993dcd081a5da5b6c365bfde1162e72b08d75ac75289920b1f"

echo "=== JARVIS macOS Local Voice Setup ==="
echo "OS: $(sw_vers -productName) $(sw_vers -productVersion) ($(uname -m))"
echo "CPU: $(sysctl -n machdep.cpu.brand_string 2>/dev/null || echo unknown)"

if ! command -v brew >/dev/null 2>&1; then
  echo "ERROR: Homebrew is required. Install from https://brew.sh and re-run." >&2
  exit 1
fi

install_if_missing() {
  local bin="$1"
  local pkg="$2"
  if command -v "$bin" >/dev/null 2>&1; then
    echo "OK: $bin found ($(command -v "$bin"))"
  else
    echo "Installing $pkg via Homebrew..."
    brew install "$pkg"
  fi
}

install_if_missing "whisper-cli" "whisper-cpp"
install_if_missing "ffmpeg" "ffmpeg"

if ! command -v say >/dev/null 2>&1; then
  echo "WARNING: macOS 'say' command not found; local TTS will be unavailable." >&2
else
  echo "OK: say found ($(command -v say))"
fi

mkdir -p "$MODEL_DIR"

download_and_verify() {
  local filename="$1"
  local expected_sha="$2"
  local dest="${MODEL_DIR}/${filename}"

  if [[ -f "$dest" ]]; then
    local actual_sha
    actual_sha="$(shasum -a 256 "$dest" | awk '{print $1}')"
    if [[ "$actual_sha" == "$expected_sha" ]]; then
      echo "OK: ${filename} already present and SHA-256 verified."
      return 0
    fi
    echo "WARNING: ${filename} checksum mismatch; re-downloading..." >&2
    rm -f "$dest"
  fi

  echo "Downloading ${filename} from official whisper.cpp repository (MIT license)..."
  curl -L --fail --progress-bar -o "${dest}.part" "${HF_BASE}/${filename}"
  local actual_sha
  actual_sha="$(shasum -a 256 "${dest}.part" | awk '{print $1}')"
  if [[ "$actual_sha" != "$expected_sha" ]]; then
    rm -f "${dest}.part"
    echo "ERROR: SHA-256 verification failed for ${filename}!" >&2
    echo "  Expected: ${expected_sha}" >&2
    echo "  Actual:   ${actual_sha}" >&2
    exit 1
  fi
  mv "${dest}.part" "$dest"
  echo "OK: ${filename} downloaded and verified (${expected_sha:0:12}...)."
}

# Recommended default for Apple M1 (8 GB RAM): Whisper Base (multilingual, ~141 MB disk, ~402 MB peak RSS)
download_and_verify "ggml-base.bin" "$BASE_SHA256"

if [[ "$WITH_TINY_EN" -eq 1 ]]; then
  download_and_verify "ggml-tiny.en.bin" "$TINY_EN_SHA256"
fi

echo ""
echo "=== First-Launch Microphone Permission Guidance ==="
echo "1. Open System Settings -> Privacy & Security -> Microphone."
echo "2. Enable access for your Terminal app or JARVIS Desktop app."
echo "3. JARVIS never persists raw microphone audio by default and never uses cloud STT."
echo "4. Typed fallback always works even if microphone access is denied."

if [[ "$SKIP_MIC_PROBE" -eq 0 ]]; then
  echo ""
  echo "=== Running Local Voice Readiness Check ==="
  PYTHONPATH="$REPO_ROOT" python3 - <<'PY'
from jarvis_voice_services.audio.permissions import check_microphone_permission
from jarvis_voice_services.stt.integrity import check_all_models, check_runtime_dependencies

print("Dependencies:", check_runtime_dependencies())
for item in check_all_models():
    print(f"Model {item.model_id}: status={item.status} path={item.path}")
perm = check_microphone_permission(probe_backend=True)
print(f"Microphone permission: state={perm.state.value} detail={perm.detail}")
PY
fi

echo ""
echo "Setup complete. Default model: ggml-base.bin (${MODEL_DIR}/ggml-base.bin)."
