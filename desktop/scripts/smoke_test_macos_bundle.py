#!/usr/bin/env python3
"""Installation and native macOS Tauri bundle smoke test.

Verifies:
1. Built JARVIS.app bundle structure, Info.plist identifier/version, and executable arch.
2. Live loopback bridge startup on an ephemeral port: health check, 401 auth rejection,
   preflight endpoint schema (no secret leakage), and clean /v1/shutdown.
"""

from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

DEFAULT_APP_PATH = os.path.join(
    REPO_ROOT,
    "desktop",
    "src-tauri",
    "target",
    "release",
    "bundle",
    "macos",
    "JARVIS.app",
)


def check_macos_bundle(app_path: str = DEFAULT_APP_PATH) -> dict:
    if not os.path.isdir(app_path):
        raise FileNotFoundError(f"macOS app bundle not found: {app_path}")
    plist_path = os.path.join(app_path, "Contents", "Info.plist")
    if not os.path.isfile(plist_path):
        raise FileNotFoundError(f"Info.plist missing inside {app_path}")
    with open(plist_path, "rb") as fh:
        plist = plistlib.load(fh)

    exe_name = plist.get("CFBundleExecutable", "")
    exe_path = os.path.join(app_path, "Contents", "MacOS", exe_name)
    if not os.path.isfile(exe_path) or not os.access(exe_path, os.X_OK):
        raise FileNotFoundError(f"Executable missing or not executable: {exe_path}")

    file_out = subprocess.run(["file", exe_path], capture_output=True, text=True, timeout=5, check=False)
    size_mb = round(
        sum(
            os.path.getsize(os.path.join(root, f))
            for root, _dirs, files in os.walk(app_path)
            for f in files
        )
        / (1024 * 1024),
        2,
    )
    return {
        "app_path": app_path,
        "bundle_id": plist.get("CFBundleIdentifier"),
        "version": plist.get("CFBundleShortVersionString"),
        "executable": exe_name,
        "binary_info": (file_out.stdout or "").strip(),
        "bundle_size_mb": size_mb,
    }


def check_bridge_smoke() -> dict:
    from jarvis_desktop_bridge.server import create_server

    token = "smoke-test-token-" + "b" * 32
    server, _, _store = create_server(host="127.0.0.1", port=0, token=token, use_persistent_db=False)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # 1. Health endpoint accessible without secret
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/health", timeout=5) as resp:
            assert resp.status == 200
            health = json.loads(resp.read().decode("utf-8"))
            assert health["ok"] is True

        # 2. Protected snapshot rejects missing token (401)
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/snapshot", timeout=5)
            raise AssertionError("Expected 401 without token")
        except urllib.error.HTTPError as err:
            assert err.code == 401
            err.close()

        # 3. Preflight returns all 7 checks without leaking token
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/preflight",
            headers={"X-Jarvis-Token": token},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 200
            raw = resp.read().decode("utf-8")
            assert token not in raw
            preflight = json.loads(raw)
            assert len(preflight["checks"]) == 7

        # 4. Graceful shutdown endpoint
        shut_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/shutdown",
            data=b"{}",
            headers={"Content-Type": "application/json", "X-Jarvis-Token": token},
            method="POST",
        )
        with urllib.request.urlopen(shut_req, timeout=5) as resp:
            assert resp.status == 200
        thread.join(timeout=3)
        return {
            "health_ok": True,
            "unauth_rejected_401": True,
            "preflight_checks_count": len(preflight["checks"]),
            "graceful_shutdown_ok": not thread.is_alive(),
        }
    finally:
        server.server_close()


def main() -> int:
    app_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_APP_PATH
    skip_bundle = "--bridge-only" in sys.argv
    report: dict = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if not skip_bundle:
        report["macos_bundle"] = check_macos_bundle(app_path)
    report["bridge_smoke"] = check_bridge_smoke()
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
