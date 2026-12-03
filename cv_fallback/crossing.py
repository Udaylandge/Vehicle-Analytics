"""Pure-Python crossing, deduplication, canonical color, and async sender helpers."""

from collections import OrderedDict
from datetime import datetime, timezone
import logging
import queue
import threading
import time
from typing import Any

import cv2
import numpy as np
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


def classify_vehicle_color(crop: np.ndarray) -> str:
    """Estimate dominant body color from lower-middle hood/doors into CANONICAL_COLORS."""
    if crop is None or crop.size == 0:
        return "other"

    h, w = crop.shape[:2]
    body = crop[int(h * 0.45) : int(h * 0.82), int(w * 0.25) : int(w * 0.75)]
    if body.size == 0:
        return "other"

    hsv = cv2.cvtColor(body, cv2.COLOR_BGR2HSV)
    h_ch = hsv[:, :, 0]
    s_ch = hsv[:, :, 1]
    v_ch = hsv[:, :, 2]

    low_sat = s_ch < 45
    chromatic = ~low_sat

    scores = {
        "black": int(np.sum((v_ch < 50) | (low_sat & (v_ch >= 50) & (v_ch <= 85)))),
        "gray": int(np.sum(low_sat & (v_ch > 85) & (v_ch <= 135))),
        "silver": int(np.sum(low_sat & (v_ch > 135) & (v_ch <= 185))),
        "white": int(np.sum(low_sat & (v_ch > 185))),
        "brown": int(np.sum(chromatic & (v_ch >= 45) & (v_ch < 115) & (h_ch <= 22))) * 2,
        "red": int(np.sum(chromatic & (v_ch >= 115) & ((h_ch <= 10) | (h_ch >= 168)))) * 2,
        "orange": int(np.sum(chromatic & (v_ch >= 115) & (h_ch >= 11) & (h_ch <= 20))) * 2,
        "yellow": int(np.sum(chromatic & (v_ch >= 90) & (h_ch >= 21) & (h_ch <= 34))) * 2,
        "green": int(np.sum(chromatic & (v_ch >= 55) & (h_ch >= 35) & (h_ch <= 85))) * 2,
        "blue": int(np.sum(chromatic & (v_ch >= 55) & (h_ch >= 86) & (h_ch <= 132))) * 2,
    }

    best_color, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_color if best_score > 0 else "other"


class LineCrossingTracker:
    """Evaluate horizontal boundary crossings and guarantee one count per track_id."""

    def __init__(self, line_y_ratio: float = 0.55, max_tracks: int = 50000):
        self.line_y_ratio = line_y_ratio
        self.max_tracks = max(1, max_tracks)
        self._prev_y: OrderedDict[int, int] = OrderedDict()
        self._counted: OrderedDict[int, None] = OrderedDict()

    def update(self, track_id: int, cy: int, frame_height: int) -> str | None:
        tid = int(track_id)
        line_y = int(frame_height * self.line_y_ratio)
        prev = self._prev_y.get(tid)
        self._prev_y[tid] = cy
        self._prev_y.move_to_end(tid)
        if len(self._prev_y) > self.max_tracks:
            self._prev_y.popitem(last=False)

        if prev is None or tid in self._counted:
            return None

        if prev < line_y <= cy:
            direction = "in"
        elif prev > line_y >= cy:
            direction = "out"
        else:
            return None

        self._counted[tid] = None
        if len(self._counted) > self.max_tracks:
            self._counted.popitem(last=False)
        return direction

    def is_counted(self, track_id: int) -> bool:
        return int(track_id) in self._counted


def build_event_payload(
    *,
    camera_id: str,
    track_id: int,
    vehicle_type: str,
    color: str,
    direction: str,
    confidence: float | None = None,
    event_time: datetime | None = None,
) -> dict[str, Any]:
    """Emit the exact same payload schema as the DeepStream pipeline."""
    ts = event_time or datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    else:
        ts = ts.astimezone(timezone.utc)

    clean_color = color.strip().lower() if color else "other"
    if clean_color not in CANONICAL_COLORS:
        clean_color = "other"

    conf_val = None
    if confidence is not None and 0.0 <= float(confidence) <= 1.0:
        conf_val = round(float(confidence), 4)

    return {
        "camera_id": camera_id,
        "track_id": int(track_id),
        "vehicle_type": vehicle_type.strip().lower(),
        "color": clean_color,
        "event_type": "line_cross",
        "direction": direction if direction in ("in", "out", "unknown") else "unknown",
        "confidence": conf_val,
        "event_time": ts.isoformat().replace("+00:00", "Z"),
    }


class AsyncEventSender:
    """Non-blocking Queue + background worker with retry/backoff accepting any 2xx."""

    def __init__(
        self,
        api_url: str,
        *,
        max_queue_size: int = 2048,
        max_retries: int = 5,
        base_backoff: float = 0.5,
        session: requests.Session | None = None,
    ):
        self.api_url = api_url
        self.queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=max_queue_size)
        self.max_retries = max_retries
        self.base_backoff = base_backoff
        self._session = session or requests.Session()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="cv-event-sender", daemon=True)

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def enqueue(self, payload: dict[str, Any]) -> bool:
        try:
            self.queue.put_nowait(payload)
            return True
        except queue.Full:
            logger.warning("event queue full; dropping track_id=%s", payload.get("track_id"))
            return False

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self._session.close()

    def send_once(self, payload: dict[str, Any]) -> bool:
        delay = self.base_backoff
        for attempt in range(1, self.max_retries + 1):
            try:
                res = self._session.post(self.api_url, json=payload, timeout=3.0)
                if 200 <= res.status_code < 300:
                    return True
                if 400 <= res.status_code < 500:
                    logger.error("API rejected payload HTTP %s: %s", res.status_code, res.text[:256])
                    return False
                logger.warning("API HTTP %s (attempt %d/%d)", res.status_code, attempt, self.max_retries)
            except requests.RequestException as exc:
                logger.warning("Backend offline (attempt %d/%d): %s", attempt, self.max_retries, exc)

            if attempt < self.max_retries and not self._stop.is_set():
                time.sleep(min(delay, 8.0))
                delay *= 2.0
        return False

    def _run(self) -> None:
        while not self._stop.is_set() or not self.queue.empty():
            try:
                item = self.queue.get(timeout=0.25)
            except queue.Empty:
                continue
            try:
                self.send_once(item)
            finally:
                self.queue.task_done()
