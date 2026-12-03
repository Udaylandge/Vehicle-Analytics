"""HTTP and SSE endpoints for vehicle analytics."""

from datetime import datetime, timezone
import logging
import queue
from typing import Any

from flask import Blueprint, Response, current_app, jsonify, request, stream_with_context
from psycopg2.extras import RealDictCursor
import requests

from .schemas import (
    ValidationError,
    parse_events_query,
    parse_time_filters,
    parse_timeseries_query,
    validate_event_payload,
)

logger = logging.getLogger(__name__)
api_bp = Blueprint("api", __name__, url_prefix="/api")


def _serialize_dt(val: Any) -> Any:
    if isinstance(val, datetime):
        dt = val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")
    return val


def _serialize_event(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["event_time"] = _serialize_dt(out.get("event_time"))
    return out


def _build_where_clause(
    *,
    dt_from: datetime | None = None,
    dt_to: datetime | None = None,
    camera_id: str | None = None,
    color: str | None = None,
    vehicle_type: str | None = None,
    direction: str | None = None,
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

    if not clauses:
        return "", params
    return "WHERE " + " AND ".join(clauses), params


@api_bp.route("/health", methods=["GET"])
def health_check():
    db_pool = current_app.extensions["db_pool"]
    try:
        db_pool.ping()
        return jsonify({"status": "ok", "database": "connected"}), 200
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


@api_bp.route("/events", methods=["POST"])
def record_event():
    raw_body = request.get_json(silent=True)
    if raw_body is None:
        raise ValidationError("Request body must be valid JSON")

    payload = validate_event_payload(raw_body)
    db_pool = current_app.extensions["db_pool"]
    broker = current_app.extensions["event_broker"]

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
                    event_type, direction, confidence, event_time
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (camera_id, track_id, event_type) DO NOTHING
                RETURNING id, camera_id, track_id, vehicle_type, color,
                          event_type, direction, confidence, event_time;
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
    )

    db_pool = current_app.extensions["db_pool"]
    with db_pool.connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"SELECT COUNT(*) AS total FROM vehicle_events {where_sql};", params)
            total = int(cur.fetchone()["total"])

            cur.execute(
                f"""
                SELECT id, camera_id, track_id, vehicle_type, color,
                       event_type, direction, confidence, event_time
                FROM vehicle_events
                {where_sql}
                ORDER BY event_time DESC, id DESC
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
                SELECT id, camera_id, track_id, vehicle_type, color,
                       event_type, direction, confidence, event_time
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


@api_bp.route("/stream-info", methods=["GET"])
def stream_info():
    settings = current_app.extensions["settings"]
    host = settings.mediamtx_public_host
    out_path = settings.rtsp_output_path
    in_path = settings.rtsp_input_path

    annotated_live = False
    readers_count = 0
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

    return (
        jsonify(
            {
                "camera_id": settings.default_camera_id,
                "annotated_live": annotated_live,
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

    def generate():
        q = broker.subscribe()
        try:
            yield ": connected\n\n"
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
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
