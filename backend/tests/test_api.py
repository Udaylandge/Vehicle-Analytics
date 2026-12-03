"""Unit and API tests for event ingestion, deduplication, summary math, and validation."""

import json
import pytest


def test_health_ok_and_down(client, fake_pool):
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "ok", "database": "connected"}

    fake_pool.healthy = False
    res_down = client.get("/api/health")
    assert res_down.status_code == 503
    assert res_down.get_json()["error"]["code"] == "database_unavailable"


def test_ingest_event_and_dedupe(client):
    payload = {
        "camera_id": "cam_1",
        "track_id": 101,
        "vehicle_type": "car",
        "color": "silver",
        "direction": "in",
        "confidence": 0.92,
        "event_time": "2026-12-03T10:15:00Z",
    }

    first = client.post("/api/events", json=payload)
    assert first.status_code == 201
    body1 = first.get_json()
    assert body1["new_event"] is True
    assert body1["event"]["color"] == "silver"
    assert body1["event"]["confidence"] == 0.92

    # Same (camera_id, track_id, event_type) must be idempotent and not double-counted
    dup = client.post("/api/events", json=payload)
    assert dup.status_code == 200
    assert dup.get_json() == {"status": "duplicate", "new_event": False}

    summary = client.get("/api/analytics/summary").get_json()
    assert summary["total_vehicles"] == 1


def test_ingest_accepts_legacy_vehicle_color_field(client):
    res = client.post(
        "/api/events",
        json={
            "camera_id": "cam_1",
            "track_id": 202,
            "vehicle_type": "truck",
            "vehicle_color": "white",
            "direction": "out",
        },
    )
    assert res.status_code == 201
    assert res.get_json()["event"]["color"] == "white"


@pytest.mark.parametrize(
    "bad_payload,expected_field",
    [
        ({}, "track_id"),
        ({"track_id": -1, "vehicle_type": "car"}, "track_id"),
        ({"track_id": 1, "vehicle_type": "spaceship"}, "vehicle_type"),
        ({"track_id": 1, "vehicle_type": "car", "color": "silver/gray"}, "color"),
        ({"track_id": 1, "vehicle_type": "car", "direction": "sideways"}, "direction"),
        ({"track_id": 1, "vehicle_type": "car", "confidence": 1.5}, "confidence"),
        ({"track_id": 1, "vehicle_type": "car", "event_time": "not-a-date"}, "event_time"),
    ],
)
def test_ingest_validation_errors(client, bad_payload, expected_field):
    res = client.post("/api/events", json=bad_payload)
    assert res.status_code == 400
    body = res.get_json()
    assert body["error"]["code"] == "validation_error"
    assert expected_field in body["error"]["details"]


def test_ingest_requires_valid_json(client):
    res = client.post("/api/events", data="not json", content_type="application/json")
    assert res.status_code == 400
    assert res.get_json()["error"]["code"] == "validation_error"


def test_summary_math_filters_and_timeseries(client):
    events = [
        {"track_id": 1, "vehicle_type": "car", "color": "white", "direction": "in", "event_time": "2026-12-03T10:01:00Z"},
        {"track_id": 2, "vehicle_type": "car", "color": "black", "direction": "in", "event_time": "2026-12-03T10:05:00Z"},
        {"track_id": 3, "vehicle_type": "truck", "color": "white", "direction": "out", "event_time": "2026-12-03T11:10:00Z"},
        {"track_id": 4, "vehicle_type": "bus", "color": "yellow", "direction": "out", "event_time": "2026-12-03T11:25:00Z"},
    ]
    for ev in events:
        assert client.post("/api/events", json=ev).status_code == 201

    summary = client.get("/api/analytics/summary").get_json()
    assert summary["total_vehicles"] == 4
    assert {r["color"]: r["count"] for r in summary["by_color"]} == {"white": 2, "black": 1, "yellow": 1}
    assert {r["vehicle_type"]: r["count"] for r in summary["by_type"]} == {"car": 2, "truck": 1, "bus": 1}
    assert {r["direction"]: r["count"] for r in summary["by_direction"]} == {"in": 2, "out": 2}
    assert len(summary["recent_events"]) == 4

    # Filter paginated /api/events
    filtered = client.get("/api/events?color=white&type=car&limit=10&offset=0").get_json()
    assert filtered["total"] == 1
    assert filtered["events"][0]["track_id"] == 1

    # Timeseries by hour
    ts = client.get("/api/analytics/timeseries?bucket=hour").get_json()
    assert ts["bucket"] == "hour"
    assert len(ts["series"]) == 2
    assert ts["series"][0]["count"] == 2
    assert ts["series"][0]["in_count"] == 2
    assert ts["series"][1]["out_count"] == 2

    # Invalid bucket
    bad_ts = client.get("/api/analytics/timeseries?bucket=week")
    assert bad_ts.status_code == 400


def test_sse_broker_receives_only_new_events(client):
    app = client.application
    broker = app.extensions["event_broker"]
    sub = broker.subscribe()
    try:
        ev = {"track_id": 55, "vehicle_type": "car", "color": "red", "direction": "in"}
        assert client.post("/api/events", json=ev).status_code == 201
        assert client.post("/api/events", json=ev).status_code == 200  # duplicate should not broadcast

        msg = sub.get_nowait()
        assert "event: vehicle\n" in msg
        payload_line = [line for line in msg.splitlines() if line.startswith("data: ")][0]
        parsed = json.loads(payload_line[6:])
        assert parsed["track_id"] == 55
        assert sub.empty()
    finally:
        broker.unsubscribe(sub)


def test_stream_info_endpoint(client):
    res = client.get("/api/stream-info")
    assert res.status_code == 200
    body = res.get_json()
    assert "webrtc_whep_url" in body
    assert "hls_url" in body
    assert body["annotated_live"] is False
