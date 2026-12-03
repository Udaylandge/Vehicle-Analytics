"""Unit tests for DeepStream event normalization, dedupe, and async queue worker."""

from datetime import datetime, timezone
from pathlib import Path
import sys

DEEPSTREAM_DIR = Path(__file__).resolve().parents[1]
if str(DEEPSTREAM_DIR) not in sys.path:
    sys.path.insert(0, str(DEEPSTREAM_DIR))

from event_pipeline import (
    BoundedTrackCache,
    CANONICAL_COLORS,
    EventSenderWorker,
    build_crossing_payload,
    normalize_color,
    parse_lc_direction,
)


def test_normalize_color_maps_aliases_and_unknowns():
    for color in CANONICAL_COLORS:
        assert normalize_color(color) == color
        assert normalize_color(f"  {color.upper()} ") == color

    assert normalize_color("grey") == "gray"
    assert normalize_color("silver/gray") == "silver"
    assert normalize_color("yellow/orange") == "yellow"
    assert normalize_color("gold") == "yellow"
    assert normalize_color("maroon") == "red"
    assert normalize_color("unknown") == "other"
    assert normalize_color(None) == "other"
    assert normalize_color("iridescent") == "other"


def test_parse_lc_direction():
    assert parse_lc_direction(["in"]) == "in"
    assert parse_lc_direction(["line-crossing-out"]) == "out"
    assert parse_lc_direction([], "Entry") == "in"
    assert parse_lc_direction([], "Exit") == "out"
    assert parse_lc_direction([]) == "unknown"


def test_bounded_track_cache_evicts_oldest():
    cache = BoundedTrackCache(max_size=2)
    assert cache.mark_if_new("cam_1", 10) is True
    assert cache.mark_if_new("cam_1", 10) is False
    assert cache.mark_if_new("cam_1", 20) is True
    assert cache.mark_if_new("cam_1", 30) is True
    assert ("cam_1", 10) not in cache
    assert ("cam_1", 20) in cache
    assert ("cam_1", 30) in cache


def test_build_crossing_payload_shape():
    ts = datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc)
    payload = build_crossing_payload(
        camera_id="cam_1",
        track_id=42,
        vehicle_type="CAR",
        color="grey",
        direction="in",
        confidence=0.87654,
        event_time=ts,
    )
    assert payload == {
        "camera_id": "cam_1",
        "track_id": 42,
        "vehicle_type": "car",
        "color": "gray",
        "event_type": "line_cross",
        "direction": "in",
        "confidence": 0.8765,
        "event_time": "2026-12-03T12:00:00Z",
    }


def test_event_sender_worker_retries_and_accepts_201():
    class FakeResponse:
        def __init__(self, status_code, text=""):
            self.status_code = status_code
            self.text = text

    class FakeSession:
        def __init__(self):
            self.calls = 0

        def post(self, url, json, timeout):
            self.calls += 1
            if self.calls == 1:
                return FakeResponse(503, "busy")
            return FakeResponse(201, '{"status": "recorded"}')

        def close(self):
            pass

    session = FakeSession()
    worker = EventSenderWorker(
        "http://localhost:8000/api/events",
        flush_interval=0.05,
        base_backoff=0.01,
        max_retries=3,
        session=session,
    )
    worker.start()
    try:
        assert worker.enqueue({"track_id": 1}) is True
        worker.queue.join()
        assert session.calls == 2
    finally:
        worker.stop()
