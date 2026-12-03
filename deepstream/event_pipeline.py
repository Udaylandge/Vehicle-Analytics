"""Shared event normalization, deduplication, and async sender worker.

Kept free of GStreamer/pyds imports so both DeepStream and the CPU fallback
share identical payload formatting and can be unit-tested without a GPU.
"""

from collections import OrderedDict
from datetime import datetime, timezone
import logging
import queue
import threading
import time
from typing import Any, Iterable

import requests

logger = logging.getLogger(__name__)

CANONICAL_COLORS: tuple[str, ...] = (
    "white",
    "black",
    "silver",
    "gray",
    "red",
    "blue",
    "green",
    "yellow",
    "orange",
    "brown",
    "other",
)

_COLOR_ALIASES = {
    "grey": "gray",
    "gold": "yellow",
    "maroon": "red",
    "silver/gray": "silver",
    "yellow/orange": "yellow",
    "unknown": "other",
    "": "other",
}


def normalize_color(raw_color: str | None) -> str:
    """Map raw classifier or heuristic color strings into CANONICAL_COLORS."""
    if not raw_color:
        return "other"
    cleaned = raw_color.strip().lower()
    if cleaned in CANONICAL_COLORS:
        return cleaned
    return _COLOR_ALIASES.get(cleaned, "other")


def parse_lc_direction(lc_status: Iterable[str] | None, dir_status: str | None = None) -> str:
    """Extract 'in' or 'out' from nvdsanalytics lcStatus / dirStatus strings."""
    candidates: list[str] = []
    if lc_status:
        candidates.extend(str(item).strip().lower() for item in lc_status)
    if dir_status:
        candidates.append(str(dir_status).strip().lower())

    for text in candidates:
        if text == "in" or text.endswith("-in") or text.endswith("_in") or "entry" in text:
            return "in"
        if text == "out" or text.endswith("-out") or text.endswith("_out") or "exit" in text:
            return "out"
    return "unknown"


class BoundedTrackCache:
    """Bounded LRU set to prevent duplicate track counting without unbounded memory growth."""

    def __init__(self, max_size: int = 50000):
        self._max_size = max(1, max_size)
        self._seen: OrderedDict[tuple[str, int], None] = OrderedDict()

    def mark_if_new(self, camera_id: str, track_id: int) -> bool:
        key = (camera_id, int(track_id))
        if key in self._seen:
            self._seen.move_to_end(key)
            return False
        self._seen[key] = None
        if len(self._seen) > self._max_size:
            self._seen.popitem(last=False)
        return True

    def __contains__(self, key: tuple[str, int]) -> bool:
        return key in self._seen

    def __len__(self) -> int:
        return len(self._seen)


def build_crossing_payload(
    *,
    camera_id: str,
    track_id: int,
    vehicle_type: str,
    color: str | None,
    direction: str,
    confidence: float | None = None,
    event_time: datetime | None = None,
) -> dict[str, Any]:
    """Build the canonical line-crossing event payload expected by POST /api/events."""
    ts = event_time or datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    else:
        ts = ts.astimezone(timezone.utc)

    conf_val = None
    if confidence is not None and 0.0 <= float(confidence) <= 1.0:
        conf_val = round(float(confidence), 4)

    return {
        "camera_id": camera_id,
        "track_id": int(track_id),
        "vehicle_type": vehicle_type.strip().lower(),
        "color": normalize_color(color),
        "event_type": "line_cross",
        "direction": direction if direction in ("in", "out", "unknown") else "unknown",
        "confidence": conf_val,
        "event_time": ts.isoformat().replace("+00:00", "Z"),
    }


class EventSenderWorker:
    """Background worker draining a Queue in micro-batches with exponential backoff."""

    def __init__(
        self,
        api_url: str,
        *,
        max_queue_size: int = 2048,
        batch_size: int = 16,
        flush_interval: float = 0.25,
        max_retries: int = 5,
        base_backoff: float = 0.5,
        session: requests.Session | None = None,
    ):
        self.api_url = api_url
        self.queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=max_queue_size)
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self.max_retries = max_retries
        self.base_backoff = base_backoff
        self._session = session or requests.Session()
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, name="event-sender", daemon=True)

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def enqueue(self, payload: dict[str, Any]) -> bool:
        """Non-blocking push used inside video/probe callbacks."""
        try:
            self.queue.put_nowait(payload)
            return True
        except queue.Full:
            logger.warning("event queue full; dropping track_id=%s", payload.get("track_id"))
            return False

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        if self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._session.close()

    def _drain_batch(self) -> list[dict[str, Any]]:
        batch: list[dict[str, Any]] = []
        try:
            first = self.queue.get(timeout=self.flush_interval)
            batch.append(first)
        except queue.Empty:
            return batch

        while len(batch) < self.batch_size:
            try:
                batch.append(self.queue.get_nowait())
            except queue.Empty:
                break
        return batch

    def _post_with_retry(self, payload: dict[str, Any]) -> bool:
        delay = self.base_backoff
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self._session.post(self.api_url, json=payload, timeout=3.0)
                if 200 <= resp.status_code < 300:
                    return True
                if 400 <= resp.status_code < 500:
                    logger.error(
                        "rejected event payload HTTP %s: %s",
                        resp.status_code,
                        resp.text[:256],
                    )
                    return False
                logger.warning(
                    "backend HTTP %s on attempt %d/%d",
                    resp.status_code,
                    attempt,
                    self.max_retries,
                )
            except requests.RequestException as exc:
                logger.warning(
                    "backend unreachable on attempt %d/%d: %s",
                    attempt,
                    self.max_retries,
                    exc,
                )

            if attempt < self.max_retries and not self._stop_event.is_set():
                time.sleep(min(delay, 8.0))
                delay *= 2.0
        return False

    def _run(self) -> None:
        while not self._stop_event.is_set() or not self.queue.empty():
            batch = self._drain_batch()
            for item in batch:
                self._post_with_retry(item)
                self.queue.task_done()
