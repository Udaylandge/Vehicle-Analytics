"""Unit tests for CPU fallback crossing geometry, false-count guards, speed estimate, color, and snapshots."""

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
    SpeedEstimator,
    build_event_payload,
    classify_vehicle_color,
    encode_vehicle_snapshot,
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


def test_line_crossing_requires_min_age_and_frames_per_side():
    tracker = LineCrossingTracker(line_y_ratio=0.5, min_track_age=4, min_frames_per_side=2)
    # Single frame on entry side then jump across must NOT trigger
    assert tracker.update(10, 40, 100) is None
    assert tracker.update(10, 60, 100) is None
    assert tracker.is_counted(10) is False

    # Valid track: 2 frames above line, then 2 frames below line (total age >= 4)
    assert tracker.update(11, 35, 100) is None
    assert tracker.update(11, 45, 100) is None
    assert tracker.update(11, 55, 100) is None  # first frame on exit side
    assert tracker.update(11, 65, 100) == "in"  # second frame on exit side confirms
    assert tracker.is_counted(11) is True


def test_speed_estimator_calculates_kmh():
    est = SpeedEstimator(enabled=True, line1_y_ratio=0.5, line2_y_ratio=0.75, distance_meters=10.0)
    assert est.update(1, 40, 100, now_ts=0.0) is None
    assert est.update(1, 55, 100, now_ts=1.0) is None  # crossed line 1
    speed = est.update(1, 80, 100, now_ts=2.0)  # crossed line 2 after 1.0s => 10 m/s = 36 km/h
    assert speed == 36.0


def test_encode_vehicle_snapshot_resizes_and_encodes_jpeg():
    frame = np.full((600, 800, 3), 120, dtype=np.uint8)
    b64 = encode_vehicle_snapshot(frame, (100, 100, 500, 500), max_dim=240)
    assert isinstance(b64, str) and len(b64) > 20


def test_classify_vehicle_color_returns_canonical_labels():
    white_crop = np.full((100, 100, 3), 245, dtype=np.uint8)
    assert classify_vehicle_color(white_crop) == "white"

    red_crop = np.zeros((100, 100, 3), dtype=np.uint8)
    red_crop[:, :, 2] = 220
    assert classify_vehicle_color(red_crop) == "red"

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
        speed_kmh=44.2,
    )
    assert sender.send_once(payload) is True
    assert payload["speed_kmh"] == 44.2
