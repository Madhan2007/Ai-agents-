"""Strict finite state machine for JARVIS voice interaction sessions.

Required states:
- Idle
- Listening
- Transcribing
- Processing
- Speaking
- Cancelled
- Error
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, List, Optional, Set

from ..contracts import VoiceSessionEvent, VoiceSessionState

logger = logging.getLogger(__name__)

VoiceEventCallback = Callable[[VoiceSessionEvent], None]

ALLOWED_TRANSITIONS: Dict[VoiceSessionState, Set[VoiceSessionState]] = {
    VoiceSessionState.IDLE: {
        VoiceSessionState.LISTENING,
        VoiceSessionState.PROCESSING,  # typed fallback shortcut
        VoiceSessionState.SPEAKING,    # direct announcement
        VoiceSessionState.CANCELLED,
        VoiceSessionState.ERROR,
    },
    VoiceSessionState.LISTENING: {
        VoiceSessionState.TRANSCRIBING,
        VoiceSessionState.IDLE,        # empty/no-speech release
        VoiceSessionState.CANCELLED,
        VoiceSessionState.ERROR,
    },
    VoiceSessionState.TRANSCRIBING: {
        VoiceSessionState.PROCESSING,
        VoiceSessionState.IDLE,        # empty transcript / review rejected
        VoiceSessionState.CANCELLED,
        VoiceSessionState.ERROR,
    },
    VoiceSessionState.PROCESSING: {
        VoiceSessionState.SPEAKING,
        VoiceSessionState.IDLE,        # muted or non-spoken response
        VoiceSessionState.CANCELLED,
        VoiceSessionState.ERROR,
    },
    VoiceSessionState.SPEAKING: {
        VoiceSessionState.IDLE,
        VoiceSessionState.CANCELLED,
        VoiceSessionState.ERROR,
    },
    VoiceSessionState.CANCELLED: {
        VoiceSessionState.IDLE,
        VoiceSessionState.LISTENING,
    },
    VoiceSessionState.ERROR: {
        VoiceSessionState.IDLE,
        VoiceSessionState.LISTENING,
    },
}


class InvalidTransitionError(ValueError):
    """Raised when attempting an illegal voice session state transition."""


class VoiceStateMachine:
    """Thread-safe voice session state machine with event history and listeners."""

    def __init__(self, session_id: str = "voice-session-local", max_history: int = 200) -> None:
        self.session_id = session_id
        self._state: VoiceSessionState = VoiceSessionState.IDLE
        self._seq: int = 0
        self._lock = threading.RLock()
        self._listeners: List[VoiceEventCallback] = []
        self._history: List[VoiceSessionEvent] = []
        self._max_history = max_history

    @property
    def state(self) -> VoiceSessionState:
        with self._lock:
            return self._state

    @property
    def sequence(self) -> int:
        with self._lock:
            return self._seq

    def add_listener(self, callback: VoiceEventCallback) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback: VoiceEventCallback) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def get_history(self) -> List[VoiceSessionEvent]:
        with self._lock:
            return list(self._history)

    def can_transition(self, target: VoiceSessionState) -> bool:
        with self._lock:
            return target in ALLOWED_TRANSITIONS.get(self._state, set())

    def transition(
        self,
        target: VoiceSessionState,
        *,
        reason: str = "",
        transcript: Optional[str] = None,
        error_code: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> VoiceSessionEvent:
        with self._lock:
            current = self._state
            if target not in ALLOWED_TRANSITIONS.get(current, set()):
                raise InvalidTransitionError(
                    f"Invalid voice state transition: {current.value} -> {target.value}"
                )
            self._state = target
            self._seq += 1
            event = VoiceSessionEvent(
                session_id=self.session_id,
                state=target,
                previous_state=current,
                seq=self._seq,
                reason=reason,
                transcript=transcript,
                error_code=error_code,
                metadata=dict(metadata) if metadata else {},
            )
            self._history.append(event)
            if len(self._history) > self._max_history:
                self._history = self._history[-self._max_history:]
            listeners = list(self._listeners)

        for listener in listeners:
            try:
                listener(event)
            except Exception as exc:
                logger.warning("Voice state listener error: %s", exc)
        return event

    def reset(self, reason: str = "reset") -> VoiceSessionEvent:
        with self._lock:
            if self._state == VoiceSessionState.IDLE:
                return VoiceSessionEvent(
                    session_id=self.session_id,
                    state=VoiceSessionState.IDLE,
                    previous_state=VoiceSessionState.IDLE,
                    seq=self._seq,
                    reason=reason,
                )
            previous = self._state
            self._state = VoiceSessionState.IDLE
            self._seq += 1
            event = VoiceSessionEvent(
                session_id=self.session_id,
                state=VoiceSessionState.IDLE,
                previous_state=previous,
                seq=self._seq,
                reason=reason,
            )
            self._history.append(event)
            listeners = list(self._listeners)

        for listener in listeners:
            try:
                listener(event)
            except Exception as exc:
                logger.warning("Voice state listener error: %s", exc)
        return event
