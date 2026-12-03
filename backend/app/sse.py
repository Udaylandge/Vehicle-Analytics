"""In-process pub/sub broker for Server-Sent Events with Last-Event-ID replay."""

from collections import deque
import json
import queue
import threading
from typing import Any


class EventBroker:
    """Broadcasts newly persisted vehicle events to connected SSE clients."""

    def __init__(self, max_queue_size: int = 256, replay_size: int = 200):
        self._subscribers: set[queue.Queue[str]] = set()
        self._lock = threading.Lock()
        self._max_queue_size = max_queue_size
        self._next_id = 0
        self._history: deque[tuple[int, str]] = deque(maxlen=replay_size)

    def subscribe(self, last_event_id: str | int | None = None) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=self._max_queue_size)
        since_id: int | None = None
        if last_event_id is not None:
            try:
                since_id = int(str(last_event_id).strip())
            except ValueError:
                since_id = None

        with self._lock:
            self._subscribers.add(q)
            if since_id is not None:
                for msg_id, frame in self._history:
                    if msg_id > since_id:
                        try:
                            q.put_nowait(frame)
                        except queue.Full:
                            break
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def publish(self, event_name: str, payload: dict[str, Any]) -> int:
        with self._lock:
            self._next_id += 1
            msg_id = self._next_id
            frame = f"id: {msg_id}\nevent: {event_name}\ndata: {json.dumps(payload, default=str)}\n\n"
            self._history.append((msg_id, frame))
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
        return msg_id
