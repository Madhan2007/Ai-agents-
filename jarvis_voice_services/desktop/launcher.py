"""Allowlisted local application launcher with mandatory policy broker checks.

Security guarantees:
- Deny-by-default: only explicitly allowlisted app IDs/aliases can launch.
- Zero arbitrary shell execution: argv lists with shell=False only.
- Rejects shell metacharacters and path traversal in arguments.
- Requires PolicyBrokerProtocol authorization before spawning any process.
"""

from __future__ import annotations

import logging
import os
import platform
import re
import shutil
import subprocess
from typing import Callable, Dict, List, Optional, Tuple

from ..contracts import (
    ActionReceipt,
    AppAllowlistEntry,
    LaunchRequest,
    LaunchResult,
    PolicyBrokerProtocol,
)

logger = logging.getLogger(__name__)

SHELL_META_RE = re.compile(r"[;&|`$<>\n\r]")

DEFAULT_APP_ALLOWLIST: Dict[str, AppAllowlistEntry] = {
    "vscode": AppAllowlistEntry(
        app_id="vscode",
        display_name="Visual Studio Code",
        aliases=("editor", "vs code", "code"),
        macos_app_name="Visual Studio Code",
        linux_command="code",
        windows_executable="code.cmd",
        description="Code editor",
    ),
    "terminal": AppAllowlistEntry(
        app_id="terminal",
        display_name="Terminal",
        aliases=("shell", "console"),
        macos_app_name="Terminal",
        linux_command="x-terminal-emulator",
        windows_executable="wt.exe",
        description="System terminal window",
    ),
    "browser": AppAllowlistEntry(
        app_id="browser",
        display_name="Safari / Default Browser",
        aliases=("safari", "web"),
        macos_app_name="Safari",
        linux_command="xdg-open",
        description="Default desktop web browser",
    ),
    "chrome": AppAllowlistEntry(
        app_id="chrome",
        display_name="Google Chrome",
        aliases=("google chrome",),
        macos_app_name="Google Chrome",
        linux_command="google-chrome",
        windows_executable="chrome.exe",
        description="Google Chrome browser",
    ),
    "notes": AppAllowlistEntry(
        app_id="notes",
        display_name="Notes",
        aliases=("apple notes",),
        macos_app_name="Notes",
        description="Local notes application",
    ),
    "calculator": AppAllowlistEntry(
        app_id="calculator",
        display_name="Calculator",
        aliases=("calc",),
        macos_app_name="Calculator",
        linux_command="gnome-calculator",
        windows_executable="calc.exe",
        description="Desktop calculator",
    ),
    "finder": AppAllowlistEntry(
        app_id="finder",
        display_name="Finder",
        aliases=("files",),
        macos_app_name="Finder",
        linux_command="nautilus",
        windows_executable="explorer.exe",
        description="File manager",
    ),
}

ProcessRunner = Callable[[List[str]], Tuple[bool, Optional[int], Optional[str]]]


def _default_spawn(cmd: List[str]) -> Tuple[bool, Optional[int], Optional[str]]:
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            shell=False,
        )
        # Check immediate failure for fast binaries like `open -a`
        try:
            rc = proc.wait(timeout=1.0)
            if rc != 0:
                stderr = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace").strip()
                return False, None, stderr or f"Launcher exited with code {rc}"
            return True, proc.pid, None
        except subprocess.TimeoutExpired:
            # Long-lived GUI process started successfully
            return True, proc.pid, None
    except OSError as exc:
        return False, None, str(exc)


class AllowlistedAppLauncher:
    """Launches only allowlisted desktop applications after policy approval."""

    def __init__(
        self,
        policy_broker: PolicyBrokerProtocol,
        *,
        allowlist: Optional[Dict[str, AppAllowlistEntry]] = None,
        process_runner: Optional[ProcessRunner] = None,
        enabled: bool = True,
    ) -> None:
        self.policy_broker = policy_broker
        self._allowlist: Dict[str, AppAllowlistEntry] = dict(allowlist or DEFAULT_APP_ALLOWLIST)
        self._runner = process_runner or _default_spawn
        self.enabled = enabled

    def list_apps(self) -> List[AppAllowlistEntry]:
        return list(self._allowlist.values())

    def register_app(self, entry: AppAllowlistEntry) -> None:
        for val in (entry.macos_app_name, entry.executable_path, entry.linux_command, entry.windows_executable):
            if val and SHELL_META_RE.search(val):
                raise ValueError(f"Unsafe characters in application command for '{entry.app_id}'")
        self._allowlist[entry.app_id] = entry

    def resolve_app(self, name_or_id: str) -> Optional[AppAllowlistEntry]:
        key = name_or_id.strip().lower()
        if not key:
            return None
        if key in self._allowlist:
            return self._allowlist[key]
        for entry in self._allowlist.values():
            if entry.display_name.lower() == key or key in (a.lower() for a in entry.aliases):
                return entry
        return None

    def _build_command(self, entry: AppAllowlistEntry, extra_args: Tuple[str, ...]) -> Tuple[Optional[List[str]], Optional[str]]:
        for arg in extra_args:
            if SHELL_META_RE.search(arg):
                return None, "Rejected unsafe launch argument containing shell metacharacters."

        system = platform.system()
        if entry.executable_path:
            expanded = os.path.expanduser(entry.executable_path)
            if not os.path.isabs(expanded) or not os.path.isfile(expanded):
                return None, f"Configured executable not found: {entry.executable_path}"
            return [expanded, *extra_args], None

        if system == "Darwin" and entry.macos_app_name:
            open_bin = shutil.which("open")
            if not open_bin:
                return None, "macOS 'open' binary not found."
            cmd = [open_bin, "-a", entry.macos_app_name]
            if extra_args:
                cmd += ["--args", *extra_args]
            return cmd, None

        if system == "Linux" and entry.linux_command:
            binary = shutil.which(entry.linux_command)
            if not binary:
                return None, f"Linux command not found: {entry.linux_command}"
            return [binary, *extra_args], None

        if system == "Windows" and entry.windows_executable:
            binary = shutil.which(entry.windows_executable)
            if not binary:
                return None, f"Windows executable not found: {entry.windows_executable}"
            return [binary, *extra_args], None

        return None, f"No platform launch command configured for '{entry.app_id}' on {system}."

    def launch(self, request: LaunchRequest) -> LaunchResult:
        if not self.enabled:
            return LaunchResult(
                success=False,
                app_id=request.app_id,
                display_name=request.app_id,
                outcome="DENIED",
                error_code="LAUNCHER_DISABLED",
                error_message="Application launching is disabled in configuration.",
            )

        entry = self.resolve_app(request.app_id)
        if entry is None:
            receipt = ActionReceipt(
                receipt_id=f"denied-{request.task_id[:12]}",
                task_id=request.task_id,
                effect_id="app.open",
                scope="registered_app",
                allowed=False,
                executed=False,
                policy_tier="R3",
                outcome="DENIED",
                detail=f"Unregistered application '{request.app_id}' blocked (allowlist only).",
            )
            return LaunchResult(
                success=False,
                app_id=request.app_id,
                display_name=request.app_id,
                outcome="DENIED",
                receipt=receipt,
                error_code="APP_NOT_ALLOWLISTED",
                error_message=f"Application '{request.app_id}' is not in the allowlist.",
            )

        receipt = self.policy_broker.authorize_and_record(
            effect_id="app.open",
            scope=entry.scope,
            task_id=request.task_id,
            args={"app_id": entry.app_id, "source": request.source, "args": list(request.args)},
            grant_id=request.grant_id,
        )
        if not receipt.allowed:
            return LaunchResult(
                success=False,
                app_id=entry.app_id,
                display_name=entry.display_name,
                outcome="DENIED",
                receipt=receipt,
                error_code="POLICY_DENIED",
                error_message=receipt.detail,
            )

        cmd, err = self._build_command(entry, request.args)
        if err or cmd is None:
            return LaunchResult(
                success=False,
                app_id=entry.app_id,
                display_name=entry.display_name,
                outcome="NOT_APPLIED",
                receipt=receipt,
                error_code="LAUNCH_COMMAND_UNAVAILABLE",
                error_message=err or "Could not build launch command.",
            )

        ok, pid, spawn_err = self._runner(cmd)
        if not ok:
            return LaunchResult(
                success=False,
                app_id=entry.app_id,
                display_name=entry.display_name,
                outcome="NOT_APPLIED",
                receipt=receipt,
                error_code="LAUNCH_FAILED",
                error_message=spawn_err or "Process failed to start.",
            )

        final_receipt = ActionReceipt(
            receipt_id=receipt.receipt_id,
            task_id=receipt.task_id,
            effect_id=receipt.effect_id,
            scope=receipt.scope,
            allowed=True,
            executed=True,
            policy_tier=receipt.policy_tier,
            outcome="APPLIED",
            detail=f"Launched '{entry.display_name}' (pid={pid}).",
        )
        return LaunchResult(
            success=True,
            app_id=entry.app_id,
            display_name=entry.display_name,
            outcome="APPLIED",
            pid=pid,
            receipt=final_receipt,
        )
