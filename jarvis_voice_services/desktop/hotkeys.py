"""Global keyboard shortcut registration service with conflict detection."""

from __future__ import annotations

import logging
import threading
from typing import Callable, Dict, List, Optional, Tuple

from ..contracts import HotkeyBinding, PolicyBrokerProtocol

logger = logging.getLogger(__name__)

HotkeyCallback = Callable[[HotkeyBinding], None]


def normalize_shortcut(shortcut: str) -> str:
    """Canonicalize modifier ordering for conflict checks."""
    parts = [p.strip().lower() for p in shortcut.split("+") if p.strip()]
    if not parts:
        return ""
    modifiers = sorted({p for p in parts[:-1]})
    key = parts[-1]
    return "+".join([*modifiers, key])


class GlobalHotkeyService:
    """Manages global shortcut bindings safely with optional broker checks."""

    def __init__(
        self,
        *,
        policy_broker: Optional[PolicyBrokerProtocol] = None,
        enabled: bool = True,
    ) -> None:
        self.policy_broker = policy_broker
        self.enabled = enabled
        self._lock = threading.RLock()
        self._bindings: Dict[str, HotkeyBinding] = {}
        self._normalized_to_id: Dict[str, str] = {}
        self._callbacks: Dict[str, HotkeyCallback] = {}
        self._active = False

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._active

    def has_native_backend(self) -> bool:
        try:
            import pynput  # type: ignore[import-not-found]  # noqa: F401
            return True
        except Exception:
            return False

    def register(
        self,
        binding: HotkeyBinding,
        callback: Optional[HotkeyCallback] = None,
    ) -> Tuple[bool, str]:
        if not self.enabled:
            return False, "Global hotkeys disabled in configuration."

        norm = normalize_shortcut(binding.shortcut)
        if not norm:
            return False, "Shortcut string cannot be empty."

        if self.policy_broker is not None:
            receipt = self.policy_broker.authorize_and_record(
                effect_id="hotkey.register",
                scope="desktop_hotkey",
                task_id=f"hotkey-{binding.binding_id}",
                args={"shortcut": norm, "action": binding.action},
            )
            if not receipt.allowed:
                return False, receipt.detail

        with self._lock:
            existing = self._normalized_to_id.get(norm)
            if existing is not None and existing != binding.binding_id:
                return False, f"Shortcut conflict: '{binding.shortcut}' already bound to '{existing}'."
            # Clean up old shortcut mapping if rebinding
            old = self._bindings.get(binding.binding_id)
            if old is not None:
                old_norm = normalize_shortcut(old.shortcut)
                if self._normalized_to_id.get(old_norm) == binding.binding_id:
                    del self._normalized_to_id[old_norm]
            self._bindings[binding.binding_id] = binding
            self._normalized_to_id[norm] = binding.binding_id
            if callback is not None:
                self._callbacks[binding.binding_id] = callback
            return True, binding.binding_id

    def unregister(self, binding_id: str) -> bool:
        with self._lock:
            old = self._bindings.pop(binding_id, None)
            self._callbacks.pop(binding_id, None)
            if old is None:
                return False
            norm = normalize_shortcut(old.shortcut)
            if self._normalized_to_id.get(norm) == binding_id:
                del self._normalized_to_id[norm]
            return True

    def trigger(self, shortcut: str) -> bool:
        """Dispatch a hotkey event (used by native listener or Tauri globalShortcut)."""
        norm = normalize_shortcut(shortcut)
        with self._lock:
            binding_id = self._normalized_to_id.get(norm)
            if binding_id is None:
                return False
            binding = self._bindings.get(binding_id)
            cb = self._callbacks.get(binding_id)
        if binding is None or not binding.enabled:
            return False
        if cb is not None:
            cb(binding)
        return True

    def list_bindings(self) -> List[HotkeyBinding]:
        with self._lock:
            return list(self._bindings.values())

    def start(self) -> bool:
        if not self.enabled:
            return False
        with self._lock:
            self._active = True
        return True

    def stop(self) -> None:
        with self._lock:
            self._active = False
