"""In-process pub/sub broker for Server-Sent Events."""

import json
import queue
import threading
from typing import Any


class EventBroker:
    """Broadcasts newly persisted vehicle events to connected SSE clients."""

    def __init__(self, max_queue_size: int = 256):
        self._subscribers: set[queue.Queue[str]] = set()
        self._lock = threading.Lock()
        self._max_queue_size = max_queue_size

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=self._max_queue_size)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def publish(self, event_name: str, payload: dict[str, Any]) -> None:
        frame = f"event: {event_name}\ndata: {json.dumps(payload, default=str)}\n\n"
        with self._lock:
            subscribers = list(self._subscribers)

        for q in subscribers:
            try:
                q.put_nowait(frame)
            except queue.Full:
                # Slow consumers drop oldest message rather than stalling API writes.
                try:
                    q.get_nowait()
                    q.put_nowait(frame)
                except queue.Empty:
                    pass
