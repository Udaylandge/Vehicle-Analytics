"""Unit and API tests for event ingestion, snapshots, insights, alerts, health, and cameras."""

import base64
from datetime import datetime, timedelta, timezone
import json
import pytest


def test_health_ok_and_down(client, fake_pool):
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"
    assert "latency_ms" in body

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
        "speed_kmh": 42.5,
        "event_time": "2026-12-03T10:15:00Z",
    }

    first = client.post("/api/events", json=payload)
    assert first.status_code == 201
    body1 = first.get_json()
    assert body1["new_event"] is True
    assert body1["event"]["color"] == "silver"
    assert body1["event"]["confidence"] == 0.92
    assert body1["event"]["speed_kmh"] == 42.5

    dup = client.post("/api/events", json=payload)
    assert dup.status_code == 200
    assert dup.get_json() == {"status": "duplicate", "new_event": False}

    summary = client.get("/api/analytics/summary").get_json()
    assert summary["total_vehicles"] == 1
    assert summary["speed_stats"]["avg_kmh"] == 42.5


def test_ingest_with_snapshot_and_serve_media(client):
    fake_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
    res = client.post(
        "/api/events",
        json={
            "camera_id": "cam_1",
            "track_id": 303,
            "vehicle_type": "car",
            "color": "blue",
            "direction": "in",
            "snapshot_b64": base64.b64encode(fake_jpg).decode("ascii"),
        },
    )
    assert res.status_code == 201
    ev = res.get_json()["event"]
    assert ev["snapshot_url"].startswith("/media/snapshots/cam_1/")

    img = client.get(ev["snapshot_url"])
    assert img.status_code == 200
    assert img.data == fake_jpg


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
        ({"track_id": 1, "vehicle_type": "car", "speed_kmh": 999}, "speed_kmh"),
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


def test_summary_math_filters_export_and_insights(client):
    now = datetime.now(timezone.utc)
    events = [
        {"track_id": 101, "vehicle_type": "car", "color": "white", "direction": "in", "speed_kmh": 40.0, "event_time": (now - timedelta(minutes=2)).isoformat()},
        {"track_id": 202, "vehicle_type": "car", "color": "black", "direction": "in", "speed_kmh": 50.0, "event_time": (now - timedelta(minutes=1)).isoformat()},
        {"track_id": 303, "vehicle_type": "truck", "color": "white", "direction": "out", "event_time": (now - timedelta(hours=2)).isoformat()},
        {"track_id": 404, "vehicle_type": "bus", "color": "yellow", "direction": "out", "event_time": (now - timedelta(hours=2, minutes=10)).isoformat()},
    ]
    for ev in events:
        assert client.post("/api/events", json=ev).status_code == 201

    summary = client.get("/api/analytics/summary").get_json()
    assert summary["total_vehicles"] == 4
    assert {r["color"]: r["count"] for r in summary["by_color"]} == {"white": 2, "black": 1, "yellow": 1}
    assert {r["vehicle_type"]: r["count"] for r in summary["by_type"]} == {"car": 2, "truck": 1, "bus": 1}
    assert {r["direction"]: r["count"] for r in summary["by_direction"]} == {"in": 2, "out": 2}
    assert summary["speed_stats"]["avg_kmh"] == 45.0
    assert summary["speed_stats"]["max_kmh"] == 50.0

    filtered = client.get("/api/events?search=202&sort_by=track_id&sort_dir=asc").get_json()
    assert filtered["total"] == 1
    assert filtered["events"][0]["track_id"] == 202

    csv_res = client.get("/api/events/export?color=white")
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.content_type
    lines = csv_res.get_data(as_text=True).strip().splitlines()
    assert len(lines) == 3

    insights = client.get("/api/analytics/insights?tz_offset=0").get_json()
    assert insights["busiest_hour"] is not None
    assert len(insights["heatmap"]) >= 1
    assert insights["current_rate_per_min"] > 0

    ts = client.get("/api/analytics/timeseries?bucket=hour").get_json()
    assert ts["bucket"] == "hour"
    assert len(ts["series"]) >= 2

    bad_ts = client.get("/api/analytics/timeseries?bucket=week")
    assert bad_ts.status_code == 400


def test_sse_broker_receives_only_new_events_and_replays_last_event_id(client):
    app = client.application
    broker = app.extensions["event_broker"]
    sub = broker.subscribe()
    try:
        ev = {"track_id": 55, "vehicle_type": "car", "color": "red", "direction": "in"}
        assert client.post("/api/events", json=ev).status_code == 201
        assert client.post("/api/events", json=ev).status_code == 200

        msg = sub.get_nowait()
        assert "event: vehicle\n" in msg
        id_line = [line for line in msg.splitlines() if line.startswith("id: ")][0]
        first_id = int(id_line[4:])
        payload_line = [line for line in msg.splitlines() if line.startswith("data: ")][0]
        parsed = json.loads(payload_line[6:])
        assert parsed["track_id"] == 55
        assert sub.empty()

        ev2 = {"track_id": 56, "vehicle_type": "car", "color": "blue", "direction": "out"}
        assert client.post("/api/events", json=ev2).status_code == 201
        replay_sub = broker.subscribe(last_event_id=first_id)
        try:
            replayed = replay_sub.get_nowait()
            assert '"track_id": 56' in replayed
            assert replay_sub.empty()
        finally:
            broker.unsubscribe(replay_sub)
    finally:
        broker.unsubscribe(sub)


def test_detector_heartbeat_system_health_and_alerts(client):
    alerts_before = client.get("/api/alerts?camera_id=cam_1").get_json()
    assert any(a["rule_type"] == "detector_offline" for a in alerts_before["active_alerts"])

    hb_res = client.post(
        "/api/health/detector",
        json={"camera_id": "cam_1", "pipeline_mode": "cv_fallback", "fps": 14.5, "queue_depth": 1},
    )
    assert hb_res.status_code == 200

    sys_health = client.get("/api/health/system?camera_id=cam_1").get_json()
    assert sys_health["database"]["status"] == "connected"
    assert sys_health["detector"]["online"] is True
    assert sys_health["detector"]["fps"] == 14.5

    alerts_after = client.get("/api/alerts?camera_id=cam_1").get_json()
    assert not any(a["rule_type"] == "detector_offline" for a in alerts_after["active_alerts"])

    rule_res = client.post(
        "/api/alerts/rules",
        json={"name": "Low Threshold", "rule_type": "high_flow_rate", "threshold": 5},
    )
    assert rule_res.status_code == 201
    rid = rule_res.get_json()["rule"]["id"]
    patch_res = client.patch(f"/api/alerts/rules/{rid}", json={"enabled": False})
    assert patch_res.status_code == 200
    assert patch_res.get_json()["rule"]["enabled"] is False


def test_cameras_and_line_config_endpoints(client):
    cams = client.get("/api/cameras").get_json()["cameras"]
    assert len(cams) >= 1

    created = client.post(
        "/api/cameras",
        json={"camera_id": "cam_2", "name": "East Overpass", "location": "NH-48"},
    )
    assert created.status_code == 201

    upd = client.put(
        "/api/cameras/cam_1/config",
        json={
            "line": {"x1_ratio": 0.1, "y1_ratio": 0.6, "x2_ratio": 0.9, "y2_ratio": 0.6},
            "direction_names": {"in": "southbound", "out": "northbound"},
            "anchor": "bottom_center",
            "min_track_age": 5,
            "min_frames_per_side": 3,
            "speed_calibration": {"enabled": True, "line2_y_ratio": 0.8, "distance_meters": 18.0},
        },
    )
    assert upd.status_code == 200
    cfg = upd.get_json()
    assert cfg["line"]["y1_ratio"] == 0.6
    assert cfg["direction_names"]["in"] == "southbound"
    assert cfg["speed_calibration"]["enabled"] is True


def test_stream_info_and_demo_seed(client):
    res = client.get("/api/stream-info")
    assert res.status_code == 200
    body = res.get_json()
    assert "webrtc_whep_url" in body
    assert "hls_url" in body
    assert body["annotated_live"] is False

    seed_res = client.post("/api/demo/seed", json={"camera_id": "cam_1", "count": 12})
    assert seed_res.status_code == 201
    assert seed_res.get_json()["created"] == 12
