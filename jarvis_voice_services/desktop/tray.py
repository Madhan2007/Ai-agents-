"""System tray integration service (framework-agnostic state and action dispatch)."""

from __future__ import annotations

import logging
import threading
from typing import Callable, Dict, List, Optional

from ..contracts import TrayMenuItem, TrayState, VoiceSessionEvent, VoiceSessionState

logger = logging.getLogger(__name__)

TrayActionHandler = Callable[[str], None]
TrayStateListener = Callable[[TrayState], None]

TOOLTIP_MAP: Dict[VoiceSessionState, str] = {
    VoiceSessionState.IDLE: "JARVIS — Ready",
    VoiceSessionState.LISTENING: "JARVIS — Listening (Mic Active)",
    VoiceSessionState.TRANSCRIBING: "JARVIS — Transcribing Locally",
    VoiceSessionState.PROCESSING: "JARVIS — Processing Request",
    VoiceSessionState.SPEAKING: "JARVIS — Speaking",
    VoiceSessionState.CANCELLED: "JARVIS — Cancelled",
    VoiceSessionState.ERROR: "JARVIS — Error (Text Fallback Available)",
}


class SystemTrayService:
    """Manages tray icon state, microphone indicator, menu items, and action hooks.

    Exposes JSON-serializable ``TrayState`` so the separate Tauri/Desktop UI
    agent can render a native tray without coupling to Python GUI libraries.
    """

    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = enabled
        self._lock = threading.RLock()
        self._running = False
        self._voice_state = VoiceSessionState.IDLE
        self._muted = False
        self._backend_connected = False
        self._handlers: Dict[str, TrayActionHandler] = {}
        self._listeners: List[TrayStateListener] = []

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def start(self) -> bool:
        if not self.enabled:
            return False
        with self._lock:
            self._running = True
        self._emit()
        return True

    def stop(self) -> None:
        with self._lock:
            self._running = False
        self._emit()

    def register_action(self, action: str, handler: TrayActionHandler) -> None:
        with self._lock:
            self._handlers[action] = handler

    def add_listener(self, listener: TrayStateListener) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def on_voice_event(self, event: VoiceSessionEvent) -> None:
        """Subscriber compatible with VoicePipelineOrchestrator.add_listener."""
        self.update_status(voice_state=event.state)

    def update_status(
        self,
        *,
        voice_state: Optional[VoiceSessionState] = None,
        muted: Optional[bool] = None,
        backend_connected: Optional[bool] = None,
    ) -> TrayState:
        with self._lock:
            if voice_state is not None:
                self._voice_state = voice_state
            if muted is not None:
                self._muted = muted
            if backend_connected is not None:
                self._backend_connected = backend_connected
        return self._emit()

    def trigger_action(self, action: str) -> bool:
        with self._lock:
            handler = self._handlers.get(action)
        if handler is None:
            logger.debug("No tray handler registered for action '%s'", action)
            return False
        handler(action)
        return True

    def get_state(self) -> TrayState:
        with self._lock:
            mic_active = self._voice_state == VoiceSessionState.LISTENING
            can_stop = self._voice_state in (
                VoiceSessionState.LISTENING,
                VoiceSessionState.TRANSCRIBING,
                VoiceSessionState.PROCESSING,
                VoiceSessionState.SPEAKING,
            )
            items = (
                TrayMenuItem("ptt", "Push to Talk", "push_to_talk.toggle", enabled=not mic_active),
                TrayMenuItem("stop", "Stop / Cancel", "voice.stop", enabled=can_stop, separator_after=True),
                TrayMenuItem("mute", "Mute Voice Output", "voice.toggle_mute", checked=self._muted),
                TrayMenuItem("show", "Open JARVIS", "ui.show", separator_after=True),
                TrayMenuItem("health", "Voice & System Diagnostics", "diagnostics.open"),
                TrayMenuItem("quit", "Quit JARVIS", "app.quit"),
            )
            return TrayState(
                voice_state=self._voice_state,
                tooltip=TOOLTIP_MAP.get(self._voice_state, "JARVIS"),
                microphone_active=mic_active,
                muted=self._muted,
                backend_connected=self._backend_connected,
                menu_items=items,
            )

    def _emit(self) -> TrayState:
        state = self.get_state()
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(state)
            except Exception as exc:
                logger.warning("Tray listener error: %s", exc)
        return state
