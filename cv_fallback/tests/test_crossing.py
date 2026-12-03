"""Unit tests for CPU fallback crossing geometry, dedupe, color vocabulary, and 2xx sender."""

from pathlib import Path
import sys

import numpy as np

CV_DIR = Path(__file__).resolve().parents[1]
if str(CV_DIR) not in sys.path:
    sys.path.insert(0, str(CV_DIR))

from crossing import (
    AsyncEventSender,
    CANONICAL_COLORS,
    LineCrossingTracker,
    build_event_payload,
    classify_vehicle_color,
)


def test_line_crossing_in_out_and_never_counts_twice():
    tracker = LineCrossingTracker(line_y_ratio=0.5)
    # Frame height 100 -> line at y=50
    assert tracker.update(1, 40, 100) is None
    assert tracker.update(1, 55, 100) == "in"
    # Subsequent crossings by same track_id must be ignored
    assert tracker.update(1, 40, 100) is None
    assert tracker.update(1, 60, 100) is None
    assert tracker.is_counted(1) is True

    # Moving upward triggers "out"
    assert tracker.update(2, 70, 100) is None
    assert tracker.update(2, 50, 100) == "out"
    assert tracker.is_counted(2) is True


def test_classify_vehicle_color_returns_canonical_labels():
    # Pure white crop (BGR 245, 245, 245)
    white_crop = np.full((100, 100, 3), 245, dtype=np.uint8)
    assert classify_vehicle_color(white_crop) == "white"

    # Pure red crop in BGR (0, 0, 220)
    red_crop = np.zeros((100, 100, 3), dtype=np.uint8)
    red_crop[:, :, 2] = 220
    assert classify_vehicle_color(red_crop) == "red"

    # Empty crop falls back to canonical "other"
    empty = np.zeros((0, 0, 3), dtype=np.uint8)
    assert classify_vehicle_color(empty) == "other"
    assert classify_vehicle_color(white_crop) in CANONICAL_COLORS


def test_async_sender_accepts_http_201():
    class Resp:
        status_code = 201
        text = '{"status":"recorded"}'

    class Sess:
        def post(self, url, json, timeout):
            return Resp()

        def close(self):
            pass

    sender = AsyncEventSender("http://localhost:8000/api/events", session=Sess())
    payload = build_event_payload(
        camera_id="cam_1",
        track_id=9,
        vehicle_type="car",
        color="white",
        direction="in",
        confidence=0.9,
    )
    assert sender.send_once(payload) is True
    assert set(payload.keys()) == {
        "camera_id",
        "track_id",
        "vehicle_type",
        "color",
        "event_type",
        "direction",
        "confidence",
        "event_time",
    }
