"""Pure-Python crossing, deduplication, speed estimation, color, snapshot, and async sender helpers.

Direction sign convention (aligned with DeepStream config_nvdsanalytics.txt):
  Given directed counting segment P1=(x1, y1) -> P2=(x2, y2) (default left-to-right
  horizontal at y=0.55*H), signed cross product s = (x2-x1)*(py-y1) - (y2-y1)*(px-x1).
  Transitioning from s < 0 to s >= 0 (top-to-bottom / increasing Y for a left-to-right
  horizontal line) emits 'in'; transitioning from s > 0 to s <= 0 (bottom-to-top /
  decreasing Y) emits 'out'.
"""

import base64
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


def encode_vehicle_snapshot(
    frame: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    max_dim: int = 240,
    jpeg_quality: int = 80,
) -> str | None:
    """Crop the vehicle bbox with slight padding, resize to max_dim, and return base64 JPEG."""
    if frame is None or frame.size == 0:
        return None
    fh, fw = frame.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in bbox]
    bw, bh = max(1, x2 - x1), max(1, y2 - y1)
    pad_x, pad_y = int(bw * 0.1), int(bh * 0.1)
    cx1 = max(0, x1 - pad_x)
    cy1 = max(0, y1 - pad_y)
    cx2 = min(fw, x2 + pad_x)
    cy2 = min(fh, y2 + pad_y)
    if cx2 <= cx1 or cy2 <= cy1:
        return None

    crop = frame[cy1:cy2, cx1:cx2]
    ch, cw = crop.shape[:2]
    scale = min(1.0, float(max_dim) / float(max(cw, ch)))
    if scale < 1.0:
        crop = cv2.resize(crop, (max(1, int(cw * scale)), max(1, int(ch * scale))), interpolation=cv2.INTER_AREA)

    ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
    if not ok:
        return None
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _segments_intersect(
    ax: float, ay: float, bx: float, by: float, cx: float, cy: float, dx: float, dy: float
) -> bool:
    """Return True if segment AB intersects segment CD (including endpoints)."""
    def ccw(p1x: float, p1y: float, p2x: float, p2y: float, p3x: float, p3y: float) -> float:
        return (p3y - p1y) * (p2x - p1x) - (p2y - p1y) * (p3x - p1x)

    if max(ax, bx) < min(cx, dx) or max(cx, dx) < min(ax, bx):
        return False
    if max(ay, by) < min(cy, dy) or max(cy, dy) < min(ay, by):
        return False

    d1 = ccw(cx, cy, dx, dy, ax, ay)
    d2 = ccw(cx, cy, dx, dy, bx, by)
    d3 = ccw(ax, ay, bx, by, cx, cy)
    d4 = ccw(ax, ay, bx, by, dx, dy)
    return ((d1 <= 0 <= d2) or (d1 >= 0 >= d2)) and ((d3 <= 0 <= d4) or (d3 >= 0 >= d4))


class LineCrossingTracker:
    """Evaluate configurable line crossings with age & multi-frame side confirmation."""

    def __init__(
        self,
        line_y_ratio: float = 0.55,
        *,
        x1_ratio: float = 0.0,
        y1_ratio: float | None = None,
        x2_ratio: float = 1.0,
        y2_ratio: float | None = None,
        min_track_age: int = 1,
        min_frames_per_side: int = 1,
        max_tracks: int = 50000,
    ):
        self.line_y_ratio = line_y_ratio
        self.x1_ratio = x1_ratio
        self.y1_ratio = line_y_ratio if y1_ratio is None else y1_ratio
        self.x2_ratio = x2_ratio
        self.y2_ratio = line_y_ratio if y2_ratio is None else y2_ratio
        self.min_track_age = max(1, int(min_track_age))
        self.min_frames_per_side = max(1, int(min_frames_per_side))
        self.max_tracks = max(1, max_tracks)
        self._tracks: OrderedDict[int, dict[str, Any]] = OrderedDict()
        self._counted: OrderedDict[int, None] = OrderedDict()

    def configure(
        self,
        *,
        x1_ratio: float,
        y1_ratio: float,
        x2_ratio: float,
        y2_ratio: float,
        min_track_age: int,
        min_frames_per_side: int,
    ) -> None:
        self.x1_ratio = float(x1_ratio)
        self.y1_ratio = float(y1_ratio)
        self.x2_ratio = float(x2_ratio)
        self.y2_ratio = float(y2_ratio)
        self.line_y_ratio = (self.y1_ratio + self.y2_ratio) / 2.0
        self.min_track_age = max(1, int(min_track_age))
        self.min_frames_per_side = max(1, int(min_frames_per_side))

    def _signed_side(self, px: float, py: float, fw: int, fh: int) -> int:
        x1 = self.x1_ratio * fw
        y1 = int(fh * self.y1_ratio) if self.y1_ratio == self.y2_ratio else self.y1_ratio * fh
        x2 = self.x2_ratio * fw
        y2 = int(fh * self.y2_ratio) if self.y1_ratio == self.y2_ratio else self.y2_ratio * fh
        cross = (x2 - x1) * (py - y1) - (y2 - y1) * (px - x1)
        if cross > 0:
            return 1
        if cross < 0:
            return -1
        return 0

    def update(
        self,
        track_id: int,
        cy: float,
        frame_height: int,
        cx: float | None = None,
        frame_width: int | None = None,
    ) -> str | None:
        tid = int(track_id)
        fw = frame_width if frame_width is not None else 1000
        px = cx if cx is not None else fw * 0.5
        py = float(cy)

        side = self._signed_side(px, py, fw, frame_height)
        st = self._tracks.get(tid)
        if st is None:
            st = {
                "age": 1,
                "neg": 1 if side < 0 else 0,
                "pos": 1 if side > 0 else 0,
                "initial_side": side,
                "prev": (px, py),
                "prev_side": side,
                "pending": None,
                "after": 0,
            }
            self._tracks[tid] = st
            self._tracks.move_to_end(tid)
            if len(self._tracks) > self.max_tracks:
                self._tracks.popitem(last=False)
            return None

        st["age"] += 1
        if side < 0:
            st["neg"] += 1
        elif side > 0:
            st["pos"] += 1
        elif st["initial_side"] < 0:
            side = 1
            st["pos"] += 1
        elif st["initial_side"] > 0:
            side = -1
            st["neg"] += 1

        self._tracks.move_to_end(tid)
        prev_x, prev_y = st["prev"]
        prev_side = st["prev_side"]
        st["prev"] = (px, py)
        st["prev_side"] = side

        if tid in self._counted:
            return None

        x1 = self.x1_ratio * fw
        y1 = int(frame_height * self.y1_ratio) if self.y1_ratio == self.y2_ratio else self.y1_ratio * frame_height
        x2 = self.x2_ratio * fw
        y2 = int(frame_height * self.y2_ratio) if self.y1_ratio == self.y2_ratio else self.y2_ratio * frame_height

        in_span = (
            (self.x1_ratio <= 0.0 and self.x2_ratio >= 1.0 and self.y1_ratio == self.y2_ratio)
            or _segments_intersect(prev_x, prev_y, px, py, x1, y1, x2, y2)
        )

        if st["pending"] is None:
            if prev_side < 0 and side > 0 and in_span and (st["neg"] >= self.min_frames_per_side):
                st["pending"] = "in"
                st["after"] = 1
            elif prev_side > 0 and side < 0 and in_span and (st["pos"] >= self.min_frames_per_side):
                st["pending"] = "out"
                st["after"] = 1
        else:
            expected_side = 1 if st["pending"] == "in" else -1
            if side == expected_side:
                st["after"] += 1
            else:
                st["pending"] = None
                st["after"] = 0

        if (
            st["pending"] is not None
            and st["age"] >= self.min_track_age
            and st["after"] >= self.min_frames_per_side
        ):
            direction = st["pending"]
            self._counted[tid] = None
            if len(self._counted) > self.max_tracks:
                self._counted.popitem(last=False)
            return direction

        return None

    def is_counted(self, track_id: int) -> bool:
        return int(track_id) in self._counted


class SpeedEstimator:
    """Two-line calibrated speed estimator (km/h, marked as estimate)."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        line1_y_ratio: float = 0.55,
        line2_y_ratio: float = 0.75,
        distance_meters: float = 15.0,
        max_tracks: int = 10000,
    ):
        self.enabled = enabled
        self.line1_y_ratio = line1_y_ratio
        self.line2_y_ratio = line2_y_ratio
        self.distance_meters = max(0.5, float(distance_meters))
        self.max_tracks = max_tracks
        self._state: OrderedDict[int, dict[str, Any]] = OrderedDict()

    def configure(self, *, enabled: bool, line1_y_ratio: float, line2_y_ratio: float, distance_meters: float) -> None:
        self.enabled = bool(enabled)
        self.line1_y_ratio = float(line1_y_ratio)
        self.line2_y_ratio = float(line2_y_ratio)
        self.distance_meters = max(0.5, float(distance_meters))

    def update(self, track_id: int, y_pos: float, frame_height: int, now_ts: float | None = None) -> float | None:
        if not self.enabled or frame_height <= 0:
            return None
        tid = int(track_id)
        ts = time.monotonic() if now_ts is None else now_ts
        y1 = self.line1_y_ratio * frame_height
        y2 = self.line2_y_ratio * frame_height
        if abs(y2 - y1) < 2:
            return None

        st = self._state.get(tid)
        if st is None:
            st = {"prev_y": y_pos, "t1": None, "t2": None, "speed": None}
            self._state[tid] = st
            self._state.move_to_end(tid)
            if len(self._state) > self.max_tracks:
                self._state.popitem(last=False)
            return None

        prev_y = st["prev_y"]
        st["prev_y"] = y_pos
        if st["speed"] is not None:
            return st["speed"]

        if (prev_y < y1 <= y_pos or prev_y > y1 >= y_pos) and st["t1"] is None:
            st["t1"] = ts
        if (prev_y < y2 <= y_pos or prev_y > y2 >= y_pos) and st["t2"] is None:
            st["t2"] = ts

        if st["t1"] is not None and st["t2"] is not None:
            dt = abs(st["t2"] - st["t1"])
            if dt >= 0.08:
                kmh = (self.distance_meters / dt) * 3.6
                if 1.0 <= kmh <= 250.0:
                    st["speed"] = round(kmh, 1)
                    return st["speed"]
        return None


def build_event_payload(
    *,
    camera_id: str,
    track_id: int,
    vehicle_type: str,
    color: str,
    direction: str,
    confidence: float | None = None,
    event_time: datetime | None = None,
    snapshot_b64: str | None = None,
    speed_kmh: float | None = None,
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

    payload: dict[str, Any] = {
        "camera_id": camera_id,
        "track_id": int(track_id),
        "vehicle_type": vehicle_type.strip().lower(),
        "color": clean_color,
        "event_type": "line_cross",
        "direction": direction if direction in ("in", "out", "unknown") else "unknown",
        "confidence": conf_val,
        "event_time": ts.isoformat().replace("+00:00", "Z"),
    }
    if snapshot_b64:
        payload["snapshot_b64"] = snapshot_b64
    if speed_kmh is not None:
        payload["speed_kmh"] = round(float(speed_kmh), 1)
    return payload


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
