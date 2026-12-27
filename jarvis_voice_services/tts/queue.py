"""Thread-safe, interruptible speech queue manager."""

from __future__ import annotations

import logging
import threading
from collections import deque
from typing import Deque, List, Optional, Tuple

from ..contracts import SpeechQueueItem, TTSProviderProtocol, TTSRequest, TTSResult

logger = logging.getLogger(__name__)


class SpeechQueueManager:
    """Serializes TTS playback with priority insertion and instant stop/cancel."""

    def __init__(
        self,
        provider: TTSProviderProtocol,
        *,
        max_queue_size: int = 16,
    ) -> None:
        self.provider = provider
        self.max_queue_size = max_queue_size
        self._lock = threading.Lock()
        self._queue: Deque[SpeechQueueItem] = deque()
        self._current_item: Optional[SpeechQueueItem] = None
        self._cancel_event = threading.Event()
        self._history: List[TTSResult] = []

    @property
    def is_speaking(self) -> bool:
        with self._lock:
            return self._current_item is not None

    def pending_count(self) -> int:
        with self._lock:
            return len(self._queue)

    def get_queue_snapshot(self) -> List[SpeechQueueItem]:
        with self._lock:
            items = []
            if self._current_item is not None:
                items.append(self._current_item)
            items.extend(self._queue)
            return items

    def enqueue(self, request: TTSRequest, *, interrupt: bool = False) -> Tuple[bool, str]:
        """Add an utterance to the queue (optionally interrupting current speech)."""
        if interrupt:
            self.stop_and_clear()

        with self._lock:
            if len(self._queue) >= self.max_queue_size:
                return False, f"Speech queue full (max {self.max_queue_size})"
            item = SpeechQueueItem(request=request, status="queued")
            # Insert higher-priority utterances ahead of lower-priority ones.
            if request.priority > 0:
                inserted = False
                new_q: Deque[SpeechQueueItem] = deque()
                for existing in self._queue:
                    if not inserted and request.priority > existing.request.priority:
                        new_q.append(item)
                        inserted = True
                    new_q.append(existing)
                if not inserted:
                    new_q.append(item)
                self._queue = new_q
            else:
                self._queue.append(item)
            return True, item.request.request_id

    def speak_next(self, *, cancel_event: Optional[threading.Event] = None) -> Optional[TTSResult]:
        """Pop and speak the next queued item synchronously."""
        with self._lock:
            if not self._queue:
                return None
            item = self._queue.popleft()
            item.status = "speaking"
            self._current_item = item
            self._cancel_event.clear()

        combined_cancel = cancel_event or self._cancel_event
        try:
            result = self.provider.synthesize_and_speak(item.request, cancel_event=combined_cancel)
            with self._lock:
                if result.cancelled or self._cancel_event.is_set():
                    item.status = "cancelled"
                elif result.success:
                    item.status = "completed"
                else:
                    item.status = "failed"
                self._history.append(result)
                self._current_item = None
            return result
        except Exception as exc:
            logger.warning("TTS queue execution error: %s", exc)
            err_result = TTSResult(
                success=False,
                request_id=item.request.request_id,
                backend=self.provider.backend_name,
                error_code="QUEUE_ERROR",
                error_message=str(exc),
            )
            with self._lock:
                item.status = "failed"
                self._history.append(err_result)
                self._current_item = None
            return err_result

    def drain(self, *, cancel_event: Optional[threading.Event] = None) -> List[TTSResult]:
        """Speak all queued items in order until empty or cancelled."""
        results: List[TTSResult] = []
        while True:
            if (cancel_event is not None and cancel_event.is_set()) or self._cancel_event.is_set():
                self.clear_pending()
                break
            res = self.speak_next(cancel_event=cancel_event)
            if res is None:
                break
            results.append(res)
            if res.cancelled:
                self.clear_pending()
                break
        return results

    def stop_current(self) -> None:
        """Interrupt currently speaking utterance without clearing pending items."""
        self._cancel_event.set()
        self.provider.stop()

    def clear_pending(self) -> int:
        """Cancel and drop all queued utterances not yet spoken."""
        with self._lock:
            count = len(self._queue)
            for item in self._queue:
                item.status = "cancelled"
            self._queue.clear()
            return count

    def stop_and_clear(self) -> int:
        """Interrupt active playback and discard all pending utterances."""
        self._cancel_event.set()
        self.provider.stop()
        return self.clear_pending()
