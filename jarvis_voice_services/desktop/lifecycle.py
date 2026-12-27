"""Application lifecycle management and graceful shutdown coordinator."""

from __future__ import annotations

import logging
import signal
import threading
import time
from enum import Enum
from typing import Callable, List, Optional, Tuple

logger = logging.getLogger(__name__)

ShutdownHook = Callable[[], None]


class LifecycleState(str, Enum):
    CREATED = "created"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    ERROR = "error"


class AppLifecycleManager:
    """Coordinates startup, signal handling, and bounded graceful shutdown."""

    def __init__(self, *, shutdown_timeout_sec: float = 5.0) -> None:
        self.shutdown_timeout_sec = shutdown_timeout_sec
        self._lock = threading.RLock()
        self._state = LifecycleState.CREATED
        self._startup_hooks: List[Tuple[str, Callable[[], None]]] = []
        self._shutdown_hooks: List[Tuple[str, ShutdownHook]] = []
        self._shutdown_errors: List[str] = []
        self._signals_installed = False

    @property
    def state(self) -> LifecycleState:
        with self._lock:
            return self._state

    @property
    def shutdown_errors(self) -> List[str]:
        with self._lock:
            return list(self._shutdown_errors)

    def register_startup(self, name: str, hook: Callable[[], None]) -> None:
        with self._lock:
            self._startup_hooks.append((name, hook))

    def register_shutdown(self, name: str, hook: ShutdownHook) -> None:
        with self._lock:
            self._shutdown_hooks.append((name, hook))

    def install_signal_handlers(self) -> bool:
        """Install SIGINT/SIGTERM handlers when invoked on the main thread."""
        if threading.current_thread() is not threading.main_thread():
            return False
        if self._signals_installed:
            return True

        def _handle(signum: int, _frame: object) -> None:
            logger.info("Received signal %d; initiating graceful shutdown.", signum)
            self.shutdown(reason=f"signal_{signum}")

        signal.signal(signal.SIGINT, _handle)
        signal.signal(signal.SIGTERM, _handle)
        self._signals_installed = True
        return True

    def start(self) -> Tuple[bool, Optional[str]]:
        with self._lock:
            if self._state == LifecycleState.RUNNING:
                return True, None
            self._state = LifecycleState.STARTING
            hooks = list(self._startup_hooks)

        for name, hook in hooks:
            try:
                hook()
            except Exception as exc:
                logger.exception("Startup hook '%s' failed", name)
                with self._lock:
                    self._state = LifecycleState.ERROR
                return False, f"Startup hook '{name}' failed: {exc}"

        with self._lock:
            self._state = LifecycleState.RUNNING
        return True, None

    def shutdown(self, *, reason: str = "requested") -> Tuple[bool, List[str]]:
        """Run shutdown hooks in LIFO order within the configured deadline."""
        with self._lock:
            if self._state in (LifecycleState.STOPPING, LifecycleState.STOPPED):
                return True, list(self._shutdown_errors)
            self._state = LifecycleState.STOPPING
            self._shutdown_errors = []
            hooks = list(reversed(self._shutdown_hooks))

        logger.info("Shutting down desktop services (reason=%s, hooks=%d)", reason, len(hooks))
        deadline = time.monotonic() + self.shutdown_timeout_sec
        errors: List[str] = []

        for name, hook in hooks:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                msg = f"Shutdown timeout reached before hook '{name}'"
                logger.warning(msg)
                errors.append(msg)
                break
            done = threading.Event()
            holder: List[Exception] = []

            def _run(h: ShutdownHook = hook, out: List[Exception] = holder, ev: threading.Event = done) -> None:
                try:
                    h()
                except Exception as exc:  # pragma: no cover - captured cleanly
                    out.append(exc)
                finally:
                    ev.set()

            thread = threading.Thread(target=_run, daemon=True)
            thread.start()
            if not done.wait(timeout=remaining):
                msg = f"Shutdown hook '{name}' exceeded timeout."
                logger.warning(msg)
                errors.append(msg)
            elif holder:
                msg = f"Shutdown hook '{name}' failed: {holder[0]}"
                logger.warning(msg)
                errors.append(msg)

        with self._lock:
            self._shutdown_errors = errors
            self._state = LifecycleState.STOPPED
        return (len(errors) == 0), errors
