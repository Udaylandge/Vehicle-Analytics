"""HTTP, media, and SSE endpoints for vehicle analytics."""

import csv
from datetime import datetime, timedelta, timezone
import io
import json
import logging
from pathlib import Path
import queue
import random
import time
from typing import Any

from flask import Blueprint, Response, current_app, jsonify, request, send_from_directory, stream_with_context
from psycopg2.extras import RealDictCursor
import requests

from .schemas import (
    CANONICAL_COLORS,
    VALID_VEHICLE_TYPES,
    ValidationError,
    parse_events_query,
    parse_time_filters,
    parse_timeseries_query,
    validate_alert_rule_payload,
    validate_camera_config_payload,
    validate_camera_payload,
    validate_event_payload,
    validate_heartbeat_payload,
)

logger = logging.getLogger(__name__)
api_bp = Blueprint("api", __name__, url_prefix="/api")
media_bp = Blueprint("media", __name__, url_prefix="/media")

SORT_COLUMN_MAP = {
    "event_time": "event_time",
    "id": "id",
    "track_id": "track_id",
    "vehicle_type": "vehicle_type",
    "color": "color",
    "direction": "direction",
    "confidence": "confidence",
    "speed_kmh": "speed_kmh",
}

DEFAULT_LINE_CONFIG = {
    "x1_ratio": 0.0,
    "y1_ratio": 0.55,
    "x2_ratio": 1.0,
    "y2_ratio": 0.55,
    "direction_in": "in",
    "direction_out": "out",
    "anchor": "bottom_center",
    "min_track_age": 4,
    "min_frames_per_side": 2,
}

DEFAULT_SPEED_CALIBRATION = {
    "enabled": False,
    "line2_y_ratio": 0.75,
    "distance_meters": 15.0,
}


def _serialize_dt(val: Any) -> Any:
    if isinstance(val, datetime):
        dt = val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")
    return val


def _serialize_event(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["event_time"] = _serialize_dt(out.get("event_time"))
    snap = out.get("snapshot_path")
    out["snapshot_url"] = f"/media/{snap.lstrip('/')}" if snap else None
    return out


def _save_snapshot(media_dir: Path, camera_id: str, track_id: int, event_time: datetime, data: bytes) -> str:
    safe_cam = "".join(ch for ch in camera_id if ch.isalnum() or ch in ("_", "-")) or "cam_1"
    rel_dir = Path("snapshots") / safe_cam
    target_dir = media_dir / rel_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    ts_ms = int(event_time.timestamp() * 1000)
    filename = f"{track_id}_{ts_ms}.jpg"
    (target_dir / filename).write_bytes(data)
    return (rel_dir / filename).as_posix()


def _load_file_line_config(cfg_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    line_cfg = dict(DEFAULT_LINE_CONFIG)
    speed_cfg = dict(DEFAULT_SPEED_CALIBRATION)
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            line_raw = raw.get("line") if isinstance(raw.get("line"), dict) else {}
            dir_raw = raw.get("direction_names") if isinstance(raw.get("direction_names"), dict) else {}
            line_cfg.update({k: line_raw[k] for k in ("x1_ratio", "y1_ratio", "x2_ratio", "y2_ratio") if k in line_raw})
            if "in" in dir_raw:
                line_cfg["direction_in"] = str(dir_raw["in"])
            if "out" in dir_raw:
                line_cfg["direction_out"] = str(dir_raw["out"])
            for k in ("anchor", "min_track_age", "min_frames_per_side"):
                if k in raw:
                    line_cfg[k] = raw[k]
            if isinstance(raw.get("speed_calibration"), dict):
                speed_cfg.update(raw["speed_calibration"])
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("failed reading counting line config %s: %s", cfg_path, exc)
    return line_cfg, speed_cfg


def _write_file_line_config(cfg_path: Path, camera_id: str, line_cfg: dict[str, Any], speed_cfg: dict[str, Any]) -> None:
    try:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "camera_id": camera_id,
            "line": {
                "x1_ratio": line_cfg["x1_ratio"],
                "y1_ratio": line_cfg["y1_ratio"],
                "x2_ratio": line_cfg["x2_ratio"],
                "y2_ratio": line_cfg["y2_ratio"],
            },
            "direction_names": {
                "in": line_cfg["direction_in"],
                "out": line_cfg["direction_out"],
            },
            "anchor": line_cfg["anchor"],
            "min_track_age": line_cfg["min_track_age"],
            "min_frames_per_side": line_cfg["min_frames_per_side"],
            "speed_calibration": speed_cfg,
        }
        cfg_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        logger.warning("unable to persist %s: %s", cfg_path, exc)


def _build_where_clause(
    *,
    dt_from: datetime | None = None,
    dt_to: datetime | None = None,
    camera_id: str | None = None,
    color: str | None = None,
    vehicle_type: str | None = None,
    direction: str | None = None,
    search: str | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if camera_id:
        clauses.append("camera_id = %s")
        params.append(camera_id)
    if color:
        clauses.append("color = %s")
        params.append(color)
    if vehicle_type:
        clauses.append("vehicle_type = %s")
        params.append(vehicle_type)
    if direction:
        clauses.append("direction = %s")
        params.append(direction)
    if dt_from:
        clauses.append("event_time >= %s")
        params.append(dt_from)
    if dt_to:
        clauses.append("event_time <= %s")
        params.append(dt_to)
    if search:
        clauses.append("CAST(track_id AS TEXT) ILIKE %s")
        params.append(f"%{search}%")

    if not clauses:
        return "", params
    return "WHERE " + " AND ".join(clauses), params


def _fetch_mediamtx_paths(mediamtx_api_url: str) -> tuple[bool, dict[str, Any]]:
    try:
        resp = requests.get(f"{mediamtx_api_url}/v3/paths/list", timeout=1.0)
        if not resp.ok:
            return False, {}
        data = resp.json()
        paths: dict[str, Any] = {}
        for item in data.get("items") or []:
            name = item.get("name")
            if not name:
                continue
            src = item.get("source")
            paths[name] = {
                "ready": bool(item.get("ready")),
                "online": bool(item.get("online", item.get("ready"))),
                "readers": len(item.get("readers") or []),
                "source_type": src.get("type") if isinstance(src, dict) else None,
                "tracks": item.get("tracks") or [],
                "bytes_received": item.get("bytesReceived", 0),
            }
        return True, paths
    except requests.RequestException:
        return False, {}


@media_bp.route("/<path:filename>", methods=["GET"])
def serve_media(filename: str):
    settings = current_app.extensions["settings"]
    return send_from_directory(settings.media_dir.resolve(), filename)


@api_bp.route("/health", methods=["GET"])
def health_check():
    db_pool = current_app.extensions["db_pool"]
    started = time.perf_counter()
    try:
        db_pool.ping()
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return jsonify({"status": "ok", "database": "connected", "latency_ms": latency_ms}), 200
    except Exception as exc:
        logger.exception("health check failed")
        return (
            jsonify(
                {
                    "error": {
                        "code": "database_unavailable",
                        "message": "Database connection failed",
                        "details": {"reason": str(exc)},
                    }
                }
            ),
            503,
        )


@api_bp.route("/health/detector", methods=["POST"])
def detector_heartbeat():
    raw_body = request.get_json(silent=True)
    if raw_body is None:
        raise ValidationError("Request body must be valid JSON")

    hb = validate_heartbeat_payload(raw_body)
    now = datetime.now(timezone.utc)
    record = {**hb, "last_heartbeat": now}
    current_app.extensions["detector_heartbeats"][hb["camera_id"]] = record

    db_pool = current_app.extensions["db_pool"]
    try:
        with db_pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO detector_heartbeats (
                        camera_id, pipeline_mode, fps, queue_depth, status, extra, last_heartbeat
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (camera_id)
                    DO UPDATE SET
                        pipeline_mode = EXCLUDED.pipeline_mode,
                        fps = EXCLUDED.fps,
                        queue_depth = EXCLUDED.queue_depth,
                        status = EXCLUDED.status,
                        extra = EXCLUDED.extra,
                        last_heartbeat = EXCLUDED.last_heartbeat;
                    """,
                    (
                        hb["camera_id"],
                        hb["pipeline_mode"],
                        hb["fps"],
                        hb["queue_depth"],
                        hb["status"],
                        json.dumps(hb["extra"]),
                        now,
                    ),
                )
            conn.commit()
    except Exception as exc:
        logger.warning("failed persisting detector heartbeat: %s", exc)

    return jsonify({"status": "ok", "camera_id": hb["camera_id"], "last_heartbeat": _serialize_dt(now)}), 200


@api_bp.route("/health/system", methods=["GET"])
def system_health():
    settings = current_app.extensions["settings"]
    db_pool = current_app.extensions["db_pool"]
    camera_id = (request.args.get("camera_id") or settings.default_camera_id).strip()
    now = datetime.now(timezone.utc)

    db_ok = False
    db_latency_ms = None
    detector_row = None
    last_event_time = None

    started = time.perf_counter()
    try:
        with db_pool.connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT 1;")
                cur.fetchone()
                db_latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
                db_ok = True

                cur.execute(
                    """
                    SELECT camera_id, pipeline_mode, fps, queue_depth, status, extra, last_heartbeat
                    FROM detector_heartbeats
                    WHERE camera_id = %s;
                    """,
                    (camera_id,),
                )
                detector_row = cur.fetchone()

                cur.execute(
                    """
                    SELECT MAX(event_time) AS last_event_time
                    FROM vehicle_events
                    WHERE camera_id = %s;
                    """,
                    (camera_id,),
                )
                ev_row = cur.fetchone()
                if ev_row:
                    last_event_time = ev_row.get("last_event_time")
    except Exception as exc:
        logger.warning("system health DB probe error: %s", exc)

    if detector_row is None:
        detector_row = current_app.extensions["detector_heartbeats"].get(camera_id)

    hb_age_sec = None
    detector_online = False
    if detector_row and detector_row.get("last_heartbeat"):
        hb_dt = detector_row["last_heartbeat"]
        if hb_dt.tzinfo is None:
            hb_dt = hb_dt.replace(tzinfo=timezone.utc)
        hb_age_sec = round(max(0.0, (now - hb_dt).total_seconds()), 1)
        detector_online = hb_age_sec <= 15.0

    last_event_age = None
    if last_event_time is not None:
        if last_event_time.tzinfo is None:
            last_event_time = last_event_time.replace(tzinfo=timezone.utc)
        last_event_age = round(max(0.0, (now - last_event_time).total_seconds()), 1)

    mtx_ok, mtx_paths = _fetch_mediamtx_paths(settings.mediamtx_api_url)
    uptime_sec = round(time.monotonic() - current_app.extensions.get("started_at", time.monotonic()), 1)

    return (
        jsonify(
            {
                "backend": {"status": "ok", "uptime_seconds": uptime_sec},
                "database": {"status": "connected" if db_ok else "error", "latency_ms": db_latency_ms},
                "mediamtx": {"reachable": mtx_ok, "paths": mtx_paths},
                "detector": {
                    "camera_id": camera_id,
                    "online": detector_online,
                    "pipeline_mode": detector_row.get("pipeline_mode") if detector_row else None,
                    "fps": detector_row.get("fps") if detector_row else 0.0,
                    "queue_depth": detector_row.get("queue_depth") if detector_row else 0,
                    "status": detector_row.get("status") if detector_row else "offline",
                    "last_heartbeat": _serialize_dt(detector_row.get("last_heartbeat")) if detector_row else None,
                    "age_seconds": hb_age_sec,
                },
                "last_event": {
                    "event_time": _serialize_dt(last_event_time),
                    "age_seconds": last_event_age,
                },
            }
        ),
        200 if db_ok else 503,
    )


@api_bp.route("/events", methods=["POST"])
def record_event():
    raw_body = request.get_json(silent=True)
    if raw_body is None:
        raise ValidationError("Request body must be valid JSON")

    payload = validate_event_payload(raw_body)
    settings = current_app.extensions["settings"]
    db_pool = current_app.extensions["db_pool"]
    broker = current_app.extensions["event_broker"]

    snapshot_path = payload.snapshot_path
    if payload.snapshot_bytes:
        snapshot_path = _save_snapshot(
            settings.media_dir,
            payload.camera_id,
            payload.track_id,
            payload.event_time,
            payload.snapshot_bytes,
        )

    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO vehicles (camera_id, track_id, vehicle_type, color, first_seen, last_seen)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (camera_id, track_id)
                DO UPDATE SET last_seen = GREATEST(vehicles.last_seen, EXCLUDED.last_seen),
                              color = EXCLUDED.color;
                """,
                (
                    payload.camera_id,
                    payload.track_id,
                    payload.vehicle_type,
                    payload.color,
                    payload.event_time,
                    payload.event_time,
                ),
            )

            cur.execute(
                """
                INSERT INTO vehicle_events (
                    camera_id, track_id, vehicle_type, color,
                    event_type, direction, confidence, event_time,
                    snapshot_path, speed_kmh
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (camera_id, track_id, event_type) DO NOTHING
                RETURNING id, camera_id, track_id, vehicle_type, color,
                          event_type, direction, confidence, event_time,
                          snapshot_path, speed_kmh;
                """,
                (
                    payload.camera_id,
                    payload.track_id,
                    payload.vehicle_type,
                    payload.color,
                    payload.event_type,
                    payload.direction,
                    payload.confidence,
                    payload.event_time,
                    snapshot_path,
                    payload.speed_kmh,
                ),
            )
            inserted = cur.fetchone()

            if inserted:
                cur.execute(
                    """
                    INSERT INTO vehicle_counts (count_date, camera_id, vehicle_type, total_count)
                    VALUES (%s, %s, %s, 1)
                    ON CONFLICT (count_date, camera_id, vehicle_type)
                    DO UPDATE SET total_count = vehicle_counts.total_count + 1;
                    """,
                    (payload.event_time.date(), payload.camera_id, payload.vehicle_type),
                )
        conn.commit()

    if inserted:
        event_data = _serialize_event(inserted)
        broker.publish("vehicle", event_data)
        return jsonify({"status": "recorded", "new_event": True, "event": event_data}), 201

    return jsonify({"status": "duplicate", "new_event": False}), 200


@api_bp.route("/events", methods=["GET"])
def list_events():
    filters = parse_events_query(request.args)
    where_sql, params = _build_where_clause(
        dt_from=filters["dt_from"],
        dt_to=filters["dt_to"],
        camera_id=filters["camera_id"],
        color=filters["color"],
        vehicle_type=filters["vehicle_type"],
        direction=filters["direction"],
        search=filters["search"],
    )
    sort_col = SORT_COLUMN_MAP[filters["sort_by"]]
    sort_dir = filters["sort_dir"].upper()

    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"SELECT COUNT(*) AS total FROM vehicle_events {where_sql};", params)
            total = int(cur.fetchone()["total"])

            cur.execute(
                f"""
                SELECT id, camera_id, track_id, vehicle_type, color,
                       event_type, direction, confidence, event_time,
                       snapshot_path, speed_kmh
                FROM vehicle_events
                {where_sql}
                ORDER BY {sort_col} {sort_dir}, id {sort_dir}
                LIMIT %s OFFSET %s;
                """,
                [*params, filters["limit"], filters["offset"]],
            )
            rows = [_serialize_event(r) for r in cur.fetchall()]

    return (
        jsonify(
            {
                "total": total,
                "limit": filters["limit"],
                "offset": filters["offset"],
                "events": rows,
            }
        ),
        200,
    )


@api_bp.route("/events/export", methods=["GET"])
def export_events_csv():
    filters = parse_events_query(request.args)
    where_sql, params = _build_where_clause(
        dt_from=filters["dt_from"],
        dt_to=filters["dt_to"],
        camera_id=filters["camera_id"],
        color=filters["color"],
        vehicle_type=filters["vehicle_type"],
        direction=filters["direction"],
        search=filters["search"],
    )
    sort_col = SORT_COLUMN_MAP[filters["sort_by"]]
    sort_dir = filters["sort_dir"].upper()

    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT id, camera_id, track_id, vehicle_type, color,
                       event_type, direction, confidence, speed_kmh, event_time, snapshot_path
                FROM vehicle_events
                {where_sql}
                ORDER BY {sort_col} {sort_dir}, id {sort_dir}
                LIMIT 5000;
                """,
                params,
            )
            rows = [_serialize_event(r) for r in cur.fetchall()]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["id", "camera_id", "track_id", "vehicle_type", "color", "direction", "confidence", "speed_kmh", "event_time_utc", "snapshot_url"]
    )
    for r in rows:
        writer.writerow(
            [
                r["id"],
                r["camera_id"],
                r["track_id"],
                r["vehicle_type"],
                r["color"],
                r["direction"],
                r.get("confidence") if r.get("confidence") is not None else "",
                r.get("speed_kmh") if r.get("speed_kmh") is not None else "",
                r["event_time"],
                r.get("snapshot_url") or "",
            ]
        )

    return Response(
        buf.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="vehicle_events.csv"'},
    )


@api_bp.route("/analytics/summary", methods=["GET"])
def get_summary():
    dt_from, dt_to, camera_id = parse_time_filters(request.args)
    where_sql, params = _build_where_clause(
        dt_from=dt_from,
        dt_to=dt_to,
        camera_id=camera_id,
    )

    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"SELECT COUNT(*) AS total FROM vehicle_events {where_sql};", params)
            total = int(cur.fetchone()["total"])

            cur.execute(
                f"""
                SELECT vehicle_type, COUNT(*)::INT AS count
                FROM vehicle_events
                {where_sql}
                GROUP BY vehicle_type
                ORDER BY count DESC, vehicle_type ASC;
                """,
                params,
            )
            by_type = [dict(r) for r in cur.fetchall()]

            cur.execute(
                f"""
                SELECT color, COUNT(*)::INT AS count
                FROM vehicle_events
                {where_sql}
                GROUP BY color
                ORDER BY count DESC, color ASC;
                """,
                params,
            )
            by_color = [dict(r) for r in cur.fetchall()]

            cur.execute(
                f"""
                SELECT direction, COUNT(*)::INT AS count
                FROM vehicle_events
                {where_sql}
                GROUP BY direction
                ORDER BY count DESC, direction ASC;
                """,
                params,
            )
            by_direction = [dict(r) for r in cur.fetchall()]

            cur.execute(
                f"""
                SELECT AVG(speed_kmh) AS avg_kmh,
                       MAX(speed_kmh) AS max_kmh,
                       COUNT(speed_kmh)::INT AS samples
                FROM vehicle_events
                {where_sql};
                """,
                params,
            )
            sp = cur.fetchone() or {}
            speed_stats = {
                "avg_kmh": round(float(sp["avg_kmh"]), 1) if sp.get("avg_kmh") is not None else None,
                "max_kmh": round(float(sp["max_kmh"]), 1) if sp.get("max_kmh") is not None else None,
                "samples": int(sp.get("samples") or 0),
            }

            cur.execute(
                f"""
                SELECT id, camera_id, track_id, vehicle_type, color,
                       event_type, direction, confidence, event_time,
                       snapshot_path, speed_kmh
                FROM vehicle_events
                {where_sql}
                ORDER BY event_time DESC, id DESC
                LIMIT 25;
                """,
                params,
            )
            recent_events = [_serialize_event(r) for r in cur.fetchall()]

    return (
        jsonify(
            {
                "total_vehicles": total,
                "by_type": by_type,
                "by_color": by_color,
                "by_direction": by_direction,
                "speed_stats": speed_stats,
                "recent_events": recent_events,
            }
        ),
        200,
    )


@api_bp.route("/analytics/timeseries", methods=["GET"])
def get_timeseries():
    query = parse_timeseries_query(request.args)
    where_sql, params = _build_where_clause(
        dt_from=query["dt_from"],
        dt_to=query["dt_to"],
        camera_id=query["camera_id"],
    )

    bucket = query["bucket"]
    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT DATE_TRUNC(%s, event_time AT TIME ZONE 'UTC') AS bucket_ts,
                       COUNT(*)::INT AS count,
                       COUNT(*) FILTER (WHERE direction = 'in')::INT AS in_count,
                       COUNT(*) FILTER (WHERE direction = 'out')::INT AS out_count
                FROM vehicle_events
                {where_sql}
                GROUP BY bucket_ts
                ORDER BY bucket_ts ASC;
                """,
                [bucket, *params],
            )
            series = [
                {
                    "timestamp": _serialize_dt(r["bucket_ts"]),
                    "count": r["count"],
                    "in_count": r["in_count"],
                    "out_count": r["out_count"],
                }
                for r in cur.fetchall()
            ]

    return jsonify({"bucket": bucket, "series": series}), 200


@api_bp.route("/analytics/insights", methods=["GET"])
def get_insights():
    dt_from, dt_to, camera_id = parse_time_filters(request.args)
    try:
        tz_offset = max(-720, min(840, int(request.args.get("tz_offset", 0))))
    except ValueError:
        tz_offset = 0

    where_sql, params = _build_where_clause(dt_from=dt_from, dt_to=dt_to, camera_id=camera_id)
    now = datetime.now(timezone.utc)
    five_min_ago = now - timedelta(minutes=5)
    hour_ago = now - timedelta(minutes=60)

    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""
                SELECT id, event_time, speed_kmh
                FROM vehicle_events
                {where_sql}
                ORDER BY event_time ASC;
                """,
                params,
            )
            rows = cur.fetchall()

    total = len(rows)
    if total == 0:
        return (
            jsonify(
                {
                    "busiest_hour": None,
                    "avg_vehicles_per_minute": 0.0,
                    "current_rate_per_min": 0.0,
                    "last_hour_avg_per_min": 0.0,
                    "rate_delta_pct": None,
                    "speed_stats": {"avg_kmh": None, "max_kmh": None, "samples": 0},
                    "heatmap": [],
                }
            ),
            200,
        )

    hour_buckets: dict[datetime, int] = {}
    heatmap_counts: dict[tuple[int, int], int] = {}
    last_5m = 0
    last_60m = 0
    speeds: list[float] = []
    min_ts = rows[0]["event_time"]
    max_ts = rows[-1]["event_time"]

    for r in rows:
        ts = r["event_time"]
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if ts >= five_min_ago:
            last_5m += 1
        if ts >= hour_ago:
            last_60m += 1
        if r.get("speed_kmh") is not None:
            speeds.append(float(r["speed_kmh"]))

        hr_utc = ts.replace(minute=0, second=0, microsecond=0)
        hour_buckets[hr_utc] = hour_buckets.get(hr_utc, 0) + 1

        local_dt = ts + timedelta(minutes=tz_offset)
        # Convert Python weekday (0=Mon..6=Sun) to JS/Postgres DOW (0=Sun..6=Sat)
        dow = (local_dt.weekday() + 1) % 7
        heatmap_counts[(dow, local_dt.hour)] = heatmap_counts.get((dow, local_dt.hour), 0) + 1

    best_hr, best_cnt = max(hour_buckets.items(), key=lambda kv: kv[1])
    span_minutes = max(1.0, (max_ts - min_ts).total_seconds() / 60.0)
    avg_per_min = round(total / span_minutes, 2)
    current_rate = round(last_5m / 5.0, 2)
    last_hour_avg = round(last_60m / 60.0, 2)
    rate_delta_pct = (
        round(((current_rate - last_hour_avg) / last_hour_avg) * 100.0, 1)
        if last_hour_avg > 0
        else None
    )

    heatmap = [
        {"dow": dow, "hour": hr, "count": cnt}
        for (dow, hr), cnt in sorted(heatmap_counts.items())
    ]

    speed_stats = {
        "avg_kmh": round(sum(speeds) / len(speeds), 1) if speeds else None,
        "max_kmh": round(max(speeds), 1) if speeds else None,
        "samples": len(speeds),
    }

    return (
        jsonify(
            {
                "busiest_hour": {"hour_iso": _serialize_dt(best_hr), "count": best_cnt},
                "avg_vehicles_per_minute": avg_per_min,
                "current_rate_per_min": current_rate,
                "last_hour_avg_per_min": last_hour_avg,
                "rate_delta_pct": rate_delta_pct,
                "speed_stats": speed_stats,
                "heatmap": heatmap,
            }
        ),
        200,
    )


@api_bp.route("/cameras", methods=["GET"])
def list_cameras():
    settings = current_app.extensions["settings"]
    db_pool = current_app.extensions["db_pool"]
    cameras: list[dict[str, Any]] = []
    try:
        with db_pool.connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT c.camera_id, c.name, c.location, c.rtsp_input_path, c.rtsp_output_path,
                           c.status, c.line_config, c.speed_calibration,
                           COUNT(e.id)::INT AS event_count
                    FROM cameras c
                    LEFT JOIN vehicle_events e ON e.camera_id = c.camera_id
                    GROUP BY c.camera_id
                    ORDER BY c.camera_id ASC;
                    """
                )
                cameras = [dict(r) for r in cur.fetchall()]
    except Exception as exc:
        logger.warning("cameras lookup failed, returning default: %s", exc)

    if not cameras:
        line_cfg, speed_cfg = _load_file_line_config(settings.counting_line_config_path)
        cameras = [
            {
                "camera_id": settings.default_camera_id,
                "name": "Sector-01 Main Gate",
                "location": "Primary Traffic Corridor",
                "rtsp_input_path": settings.rtsp_input_path,
                "rtsp_output_path": settings.rtsp_output_path,
                "status": "active",
                "line_config": line_cfg,
                "speed_calibration": speed_cfg,
                "event_count": 0,
            }
        ]

    return jsonify({"cameras": cameras}), 200


@api_bp.route("/cameras", methods=["POST"])
def upsert_camera():
    raw_body = request.get_json(silent=True)
    if raw_body is None:
        raise ValidationError("Request body must be valid JSON")

    cam = validate_camera_payload(raw_body)
    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO cameras (camera_id, name, location, rtsp_input_path, rtsp_output_path)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (camera_id)
                DO UPDATE SET name = EXCLUDED.name,
                              location = EXCLUDED.location,
                              rtsp_input_path = EXCLUDED.rtsp_input_path,
                              rtsp_output_path = EXCLUDED.rtsp_output_path,
                              updated_at = NOW()
                RETURNING camera_id, name, location, rtsp_input_path, rtsp_output_path,
                          status, line_config, speed_calibration;
                """,
                (
                    cam["camera_id"],
                    cam["name"],
                    cam["location"],
                    cam["rtsp_input_path"],
                    cam["rtsp_output_path"],
                ),
            )
            saved = dict(cur.fetchone())
        conn.commit()
    return jsonify({"camera": saved}), 201


@api_bp.route("/cameras/<camera_id>/config", methods=["GET"])
def get_camera_config(camera_id: str):
    settings = current_app.extensions["settings"]
    db_pool = current_app.extensions["db_pool"]
    line_cfg, speed_cfg = _load_file_line_config(settings.counting_line_config_path)

    try:
        with db_pool.connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT camera_id, line_config, speed_calibration FROM cameras WHERE camera_id = %s;",
                    (camera_id,),
                )
                row = cur.fetchone()
                if row:
                    if isinstance(row.get("line_config"), dict):
                        line_cfg.update(row["line_config"])
                    if isinstance(row.get("speed_calibration"), dict):
                        speed_cfg.update(row["speed_calibration"])
    except Exception as exc:
        logger.warning("camera config DB lookup failed: %s", exc)

    return (
        jsonify(
            {
                "camera_id": camera_id,
                "line": {
                    "x1_ratio": line_cfg["x1_ratio"],
                    "y1_ratio": line_cfg["y1_ratio"],
                    "x2_ratio": line_cfg["x2_ratio"],
                    "y2_ratio": line_cfg["y2_ratio"],
                },
                "direction_names": {
                    "in": line_cfg["direction_in"],
                    "out": line_cfg["direction_out"],
                },
                "anchor": line_cfg["anchor"],
                "min_track_age": line_cfg["min_track_age"],
                "min_frames_per_side": line_cfg["min_frames_per_side"],
                "speed_calibration": speed_cfg,
            }
        ),
        200,
    )


@api_bp.route("/cameras/<camera_id>/config", methods=["PUT"])
def update_camera_config(camera_id: str):
    raw_body = request.get_json(silent=True)
    if raw_body is None:
        raise ValidationError("Request body must be valid JSON")

    parsed = validate_camera_config_payload(raw_body)
    line_cfg = parsed["line_config"]
    speed_cfg = parsed["speed_calibration"]

    settings = current_app.extensions["settings"]
    db_pool = current_app.extensions["db_pool"]

    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO cameras (camera_id, name, line_config, speed_calibration)
                VALUES (%s, %s, %s::jsonb, %s::jsonb)
                ON CONFLICT (camera_id)
                DO UPDATE SET line_config = EXCLUDED.line_config,
                              speed_calibration = EXCLUDED.speed_calibration,
                              updated_at = NOW()
                RETURNING camera_id, line_config, speed_calibration;
                """,
                (
                    camera_id,
                    camera_id,
                    json.dumps(line_cfg),
                    json.dumps(speed_cfg),
                ),
            )
            cur.fetchone()
        conn.commit()

    if camera_id == settings.default_camera_id:
        _write_file_line_config(settings.counting_line_config_path, camera_id, line_cfg, speed_cfg)

    return get_camera_config(camera_id)


@api_bp.route("/alerts", methods=["GET"])
def list_alerts():
    settings = current_app.extensions["settings"]
    db_pool = current_app.extensions["db_pool"]
    camera_id = (request.args.get("camera_id") or settings.default_camera_id).strip()
    now = datetime.now(timezone.utc)

    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT id, camera_id, name, rule_type, threshold, enabled, created_at
                FROM alert_rules
                WHERE camera_id IS NULL OR camera_id = %s
                ORDER BY id ASC;
                """,
                (camera_id,),
            )
            rules = [dict(r) for r in cur.fetchall()]

            cur.execute(
                """
                SELECT COUNT(*) FILTER (WHERE event_time >= %s)::INT AS last_min_count,
                       MAX(event_time) AS last_event_time
                FROM vehicle_events
                WHERE camera_id = %s;
                """,
                (now - timedelta(minutes=1), camera_id),
            )
            ev_stats = cur.fetchone() or {"last_min_count": 0, "last_event_time": None}

            cur.execute(
                "SELECT last_heartbeat FROM detector_heartbeats WHERE camera_id = %s;",
                (camera_id,),
            )
            hb_row = cur.fetchone()

    if hb_row is None:
        hb_row = current_app.extensions["detector_heartbeats"].get(camera_id)

    last_min_count = int(ev_stats.get("last_min_count") or 0)
    last_event_time = ev_stats.get("last_event_time")
    last_event_age_min = None
    if last_event_time is not None:
        if last_event_time.tzinfo is None:
            last_event_time = last_event_time.replace(tzinfo=timezone.utc)
        last_event_age_min = (now - last_event_time).total_seconds() / 60.0

    hb_age_sec = None
    if hb_row and hb_row.get("last_heartbeat"):
        hb_dt = hb_row["last_heartbeat"]
        if hb_dt.tzinfo is None:
            hb_dt = hb_dt.replace(tzinfo=timezone.utc)
        hb_age_sec = (now - hb_dt).total_seconds()

    active_alerts: list[dict[str, Any]] = []
    for rule in rules:
        rule["created_at"] = _serialize_dt(rule.get("created_at"))
        if not rule.get("enabled"):
            continue
        rtype = rule["rule_type"]
        thresh = float(rule["threshold"])
        if rtype == "high_flow_rate" and last_min_count > thresh:
            active_alerts.append(
                {
                    "rule_id": rule["id"],
                    "rule_type": rtype,
                    "severity": "warning",
                    "name": rule["name"],
                    "message": f"Flow rate {last_min_count} veh/min exceeds threshold {int(thresh)}/min on {camera_id}",
                    "observed_value": last_min_count,
                    "threshold": thresh,
                    "camera_id": camera_id,
                    "triggered_at": _serialize_dt(now),
                }
            )
        elif rtype == "feed_stalled" and (last_event_age_min is not None and last_event_age_min > thresh):
            active_alerts.append(
                {
                    "rule_id": rule["id"],
                    "rule_type": rtype,
                    "severity": "critical",
                    "name": rule["name"],
                    "message": f"No crossings recorded for {last_event_age_min:.1f} min (threshold {thresh:.1f} min) on {camera_id}",
                    "observed_value": round(last_event_age_min, 1),
                    "threshold": thresh,
                    "camera_id": camera_id,
                    "triggered_at": _serialize_dt(now),
                }
            )
        elif rtype == "detector_offline" and (hb_age_sec is None or hb_age_sec > thresh):
            msg = (
                f"Detector has not sent a heartbeat yet for {camera_id}"
                if hb_age_sec is None
                else f"Detector heartbeat lost ({hb_age_sec:.0f}s > {thresh:.0f}s) on {camera_id}"
            )
            active_alerts.append(
                {
                    "rule_id": rule["id"],
                    "rule_type": rtype,
                    "severity": "critical",
                    "name": rule["name"],
                    "message": msg,
                    "observed_value": round(hb_age_sec, 1) if hb_age_sec is not None else None,
                    "threshold": thresh,
                    "camera_id": camera_id,
                    "triggered_at": _serialize_dt(now),
                }
            )

    return jsonify({"camera_id": camera_id, "rules": rules, "active_alerts": active_alerts}), 200


@api_bp.route("/alerts/rules", methods=["POST"])
def create_alert_rule():
    raw_body = request.get_json(silent=True)
    if raw_body is None:
        raise ValidationError("Request body must be valid JSON")

    rule = validate_alert_rule_payload(raw_body)
    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                INSERT INTO alert_rules (camera_id, name, rule_type, threshold, enabled)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, camera_id, name, rule_type, threshold, enabled, created_at;
                """,
                (rule["camera_id"], rule["name"], rule["rule_type"], rule["threshold"], rule["enabled"]),
            )
            created = dict(cur.fetchone())
        conn.commit()
    created["created_at"] = _serialize_dt(created.get("created_at"))
    return jsonify({"rule": created}), 201


@api_bp.route("/alerts/rules/<int:rule_id>", methods=["PATCH"])
def update_alert_rule(rule_id: int):
    raw_body = request.get_json(silent=True)
    if not isinstance(raw_body, dict):
        raise ValidationError("Request body must be a JSON object")

    updates: list[str] = []
    params: list[Any] = []
    if "enabled" in raw_body:
        updates.append("enabled = %s")
        params.append(bool(raw_body["enabled"]))
    if "threshold" in raw_body:
        try:
            thresh = float(raw_body["threshold"])
            if thresh <= 0:
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise ValidationError("Invalid threshold", {"threshold": "Must be > 0"}) from exc
        updates.append("threshold = %s")
        params.append(thresh)
    if "name" in raw_body:
        name = str(raw_body["name"] or "").strip()
        if not name:
            raise ValidationError("Invalid name", {"name": "Must be non-empty"})
        updates.append("name = %s")
        params.append(name[:128])

    if not updates:
        raise ValidationError("No updatable fields provided")

    params.append(rule_id)
    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""
                UPDATE alert_rules
                SET {', '.join(updates)}
                WHERE id = %s
                RETURNING id, camera_id, name, rule_type, threshold, enabled, created_at;
                """,
                params,
            )
            row = cur.fetchone()
        conn.commit()
    if not row:
        return jsonify({"error": {"code": "not_found", "message": "Alert rule not found"}}), 404
    out = dict(row)
    out["created_at"] = _serialize_dt(out.get("created_at"))
    return jsonify({"rule": out}), 200


@api_bp.route("/alerts/rules/<int:rule_id>", methods=["DELETE"])
def delete_alert_rule(rule_id: int):
    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM alert_rules WHERE id = %s RETURNING id;", (rule_id,))
            deleted = cur.fetchone()
        conn.commit()
    if not deleted:
        return jsonify({"error": {"code": "not_found", "message": "Alert rule not found"}}), 404
    return jsonify({"deleted": True, "id": rule_id}), 200


@api_bp.route("/demo/seed", methods=["POST"])
def seed_demo_data():
    settings = current_app.extensions["settings"]
    db_pool = current_app.extensions["db_pool"]
    broker = current_app.extensions["event_broker"]
    body = request.get_json(silent=True) or {}
    camera_id = str(body.get("camera_id") or settings.default_camera_id).strip() or "cam_1"
    count = max(5, min(200, int(body.get("count", 48))))
    now = datetime.now(timezone.utc)
    base_track = int(now.timestamp() * 10) % 900000

    colors = [c for c in CANONICAL_COLORS if c != "other"]
    types = ["car", "car", "car", "car", "truck", "bus", "motorcycle", "van"]
    dirs = ["in", "in", "out"]

    inserted_events: list[dict[str, Any]] = []
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            for idx in range(count):
                # Spread across last 24h plus a cluster in the last 10m for live feel
                if idx >= count - 8:
                    delta = timedelta(minutes=(count - idx))
                else:
                    delta = timedelta(hours=random.uniform(0.2, 23.5))
                ev_time = now - delta
                tid = base_track + idx
                vtype = random.choice(types)
                color = random.choice(colors)
                direction = random.choice(dirs)
                conf = round(random.uniform(0.74, 0.98), 2)
                speed = round(random.uniform(24.0, 68.0), 1)

                cur.execute(
                    """
                    INSERT INTO vehicles (camera_id, track_id, vehicle_type, color, first_seen, last_seen)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (camera_id, track_id)
                    DO UPDATE SET last_seen = GREATEST(vehicles.last_seen, EXCLUDED.last_seen),
                                  color = EXCLUDED.color;
                    """,
                    (camera_id, tid, vtype, color, ev_time, ev_time),
                )
                cur.execute(
                    """
                    INSERT INTO vehicle_events (
                        camera_id, track_id, vehicle_type, color,
                        event_type, direction, confidence, event_time, speed_kmh
                    )
                    VALUES (%s, %s, %s, %s, 'line_cross', %s, %s, %s, %s)
                    ON CONFLICT (camera_id, track_id, event_type) DO NOTHING
                    RETURNING id, camera_id, track_id, vehicle_type, color,
                              event_type, direction, confidence, event_time,
                              snapshot_path, speed_kmh;
                    """,
                    (camera_id, tid, vtype, color, direction, conf, ev_time, speed),
                )
                row = cur.fetchone()
                if row:
                    inserted_events.append(_serialize_event(row))
                    cur.execute(
                        """
                        INSERT INTO vehicle_counts (count_date, camera_id, vehicle_type, total_count)
                        VALUES (%s, %s, %s, 1)
                        ON CONFLICT (count_date, camera_id, vehicle_type)
                        DO UPDATE SET total_count = vehicle_counts.total_count + 1;
                        """,
                        (ev_time.date(), camera_id, vtype),
                    )
        conn.commit()

    if inserted_events:
        broker.publish("vehicle", inserted_events[-1])

    return jsonify({"status": "seeded", "created": len(inserted_events), "camera_id": camera_id}), 201


@api_bp.route("/stream-info", methods=["GET"])
def stream_info():
    settings = current_app.extensions["settings"]
    db_pool = current_app.extensions["db_pool"]
    host = settings.mediamtx_public_host
    camera_id = (request.args.get("camera_id") or settings.default_camera_id).strip()
    out_path = settings.rtsp_output_path
    in_path = settings.rtsp_input_path

    try:
        with db_pool.connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT rtsp_input_path, rtsp_output_path FROM cameras WHERE camera_id = %s;",
                    (camera_id,),
                )
                cam_row = cur.fetchone()
                if cam_row:
                    in_path = (cam_row.get("rtsp_input_path") or in_path).strip("/")
                    out_path = (cam_row.get("rtsp_output_path") or out_path).strip("/")
    except Exception:
        pass

    annotated_live = False
    readers_count = 0
    input_live = False
    try:
        resp = requests.get(
            f"{settings.mediamtx_api_url}/v3/paths/get/{out_path}",
            timeout=0.8,
        )
        if resp.ok:
            path_data = resp.json()
            annotated_live = bool(path_data.get("ready"))
            readers_count = len(path_data.get("readers") or [])
    except requests.RequestException:
        pass

    try:
        in_resp = requests.get(
            f"{settings.mediamtx_api_url}/v3/paths/get/{in_path}",
            timeout=0.5,
        )
        if in_resp.ok:
            input_live = bool(in_resp.json().get("ready"))
    except requests.RequestException:
        pass

    return (
        jsonify(
            {
                "camera_id": camera_id,
                "annotated_live": annotated_live,
                "input_live": input_live,
                "readers": readers_count,
                "webrtc_whep_url": f"http://{host}:{settings.webrtc_port}/{out_path}/whep",
                "hls_url": f"http://{host}:{settings.hls_port}/{out_path}/index.m3u8",
                "rtsp_input_url": f"rtsp://{host}:{settings.rtsp_port}/{in_path}",
                "rtsp_annotated_url": f"rtsp://{host}:{settings.rtsp_port}/{out_path}",
            }
        ),
        200,
    )


@api_bp.route("/stream/events", methods=["GET"])
def stream_events():
    broker = current_app.extensions["event_broker"]
    last_event_id = request.headers.get("Last-Event-ID") or request.args.get("lastEventId")

    def generate():
        q = broker.subscribe(last_event_id=last_event_id)
        try:
            yield "retry: 3000\n: connected\n\n"
            while True:
                try:
                    msg = q.get(timeout=15)
                    yield msg
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            broker.unsubscribe(q)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
