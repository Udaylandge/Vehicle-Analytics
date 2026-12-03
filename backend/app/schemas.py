"""Request validation and canonical vocabulary definitions."""

import base64
import binascii
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

# Canonical color vocabulary shared across DeepStream labels, CPU fallback, API, and UI.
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

VALID_VEHICLE_TYPES: tuple[str, ...] = (
    "car",
    "motorcycle",
    "bicycle",
    "bus",
    "truck",
    "van",
    "other",
)

VALID_DIRECTIONS: tuple[str, ...] = ("in", "out", "unknown")
VALID_BUCKETS: tuple[str, ...] = ("minute", "hour", "day")
VALID_SORT_FIELDS: tuple[str, ...] = (
    "event_time",
    "id",
    "track_id",
    "vehicle_type",
    "color",
    "direction",
    "confidence",
    "speed_kmh",
)
VALID_ANCHORS: tuple[str, ...] = ("centroid", "bottom_center")
VALID_RULE_TYPES: tuple[str, ...] = ("high_flow_rate", "feed_stalled", "detector_offline")

MAX_SNAPSHOT_BYTES = 512 * 1024


class ValidationError(Exception):
    """Raised when request JSON or query parameters fail schema checks."""

    def __init__(self, message: str, details: dict[str, str] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


@dataclass(frozen=True)
class EventPayload:
    camera_id: str
    track_id: int
    vehicle_type: str
    color: str
    event_type: str
    direction: str
    confidence: float | None
    event_time: datetime
    snapshot_path: str | None = None
    snapshot_bytes: bytes | None = None
    speed_kmh: float | None = None


def parse_iso_utc(raw: str, field_name: str = "timestamp") -> datetime:
    """Parse an ISO-8601 timestamp string and normalize it to UTC."""
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(
            f"Invalid {field_name}",
            {field_name: "Must be a valid ISO-8601 timestamp"},
        ) from exc

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_float(
    raw: Any,
    field_name: str,
    *,
    min_val: float | None = None,
    max_val: float | None = None,
    errors: dict[str, str],
) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        errors[field_name] = "Must be a number"
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        errors[field_name] = "Must be a number"
        return None
    if min_val is not None and val < min_val:
        errors[field_name] = f"Must be >= {min_val}"
        return None
    if max_val is not None and val > max_val:
        errors[field_name] = f"Must be <= {max_val}"
        return None
    return val


def validate_event_payload(data: Any) -> EventPayload:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object")

    errors: dict[str, str] = {}

    camera_id = str(data.get("camera_id") or "cam_1").strip()
    if not camera_id or len(camera_id) > 64 or "/" in camera_id or "\\" in camera_id or ".." in camera_id:
        errors["camera_id"] = "Must be a safe non-empty string up to 64 characters"

    raw_track_id = data.get("track_id")
    track_id: int | None = None
    if raw_track_id is None or isinstance(raw_track_id, bool):
        errors["track_id"] = "Required integer"
    else:
        try:
            track_id = int(raw_track_id)
            if track_id < 0:
                errors["track_id"] = "Must be >= 0"
        except (TypeError, ValueError):
            errors["track_id"] = "Must be an integer"

    raw_type = data.get("vehicle_type")
    if not isinstance(raw_type, str) or not raw_type.strip():
        errors["vehicle_type"] = f"Required; one of {', '.join(VALID_VEHICLE_TYPES)}"
        vehicle_type = ""
    else:
        vehicle_type = raw_type.strip().lower()
        if vehicle_type not in VALID_VEHICLE_TYPES:
            errors["vehicle_type"] = f"Unsupported value '{vehicle_type}'; expected {', '.join(VALID_VEHICLE_TYPES)}"

    raw_color = data.get("color") if "color" in data else data.get("vehicle_color", "other")
    if raw_color is None:
        color = "other"
    elif not isinstance(raw_color, str):
        errors["color"] = f"Must be one of {', '.join(CANONICAL_COLORS)}"
        color = ""
    else:
        color = raw_color.strip().lower()
        if color not in CANONICAL_COLORS:
            errors["color"] = f"Unsupported color '{color}'; expected {', '.join(CANONICAL_COLORS)}"

    event_type = str(data.get("event_type") or "line_cross").strip().lower()
    if not event_type or len(event_type) > 32:
        errors["event_type"] = "Must be a non-empty string up to 32 characters"

    raw_direction = data.get("direction", "unknown")
    if not isinstance(raw_direction, str):
        errors["direction"] = f"Must be one of {', '.join(VALID_DIRECTIONS)}"
        direction = "unknown"
    else:
        direction = raw_direction.strip().lower()
        if direction not in VALID_DIRECTIONS:
            errors["direction"] = f"Must be one of {', '.join(VALID_DIRECTIONS)}"

    confidence = _parse_float(
        data.get("confidence"),
        "confidence",
        min_val=0.0,
        max_val=1.0,
        errors=errors,
    )

    speed_kmh = _parse_float(
        data.get("speed_kmh"),
        "speed_kmh",
        min_val=0.0,
        max_val=400.0,
        errors=errors,
    )

    snapshot_path: str | None = None
    raw_snap_path = data.get("snapshot_path")
    if raw_snap_path is not None:
        if not isinstance(raw_snap_path, str):
            errors["snapshot_path"] = "Must be a relative path string"
        else:
            cleaned = raw_snap_path.strip().lstrip("/")
            if ".." in cleaned or len(cleaned) > 512:
                errors["snapshot_path"] = "Invalid snapshot path"
            elif cleaned:
                snapshot_path = cleaned

    snapshot_bytes: bytes | None = None
    raw_b64 = data.get("snapshot_b64")
    if raw_b64 is not None:
        if not isinstance(raw_b64, str):
            errors["snapshot_b64"] = "Must be a base64-encoded JPEG string"
        elif raw_b64.strip():
            encoded = raw_b64.strip()
            if "," in encoded and encoded.startswith("data:"):
                encoded = encoded.split(",", 1)[1]
            try:
                decoded = base64.b64decode(encoded, validate=True)
                if len(decoded) > MAX_SNAPSHOT_BYTES:
                    errors["snapshot_b64"] = f"Exceeds maximum size ({MAX_SNAPSHOT_BYTES} bytes)"
                else:
                    snapshot_bytes = decoded
            except (binascii.Error, ValueError):
                errors["snapshot_b64"] = "Invalid base64 encoding"

    raw_time = data.get("event_time")
    if raw_time is None:
        event_time = datetime.now(timezone.utc)
    elif not isinstance(raw_time, str):
        errors["event_time"] = "Must be an ISO-8601 timestamp string"
        event_time = datetime.now(timezone.utc)
    else:
        try:
            event_time = parse_iso_utc(raw_time, "event_time")
        except ValidationError as exc:
            errors.update(exc.details)
            event_time = datetime.now(timezone.utc)

    if errors:
        raise ValidationError("Invalid event payload", errors)

    assert track_id is not None
    return EventPayload(
        camera_id=camera_id,
        track_id=track_id,
        vehicle_type=vehicle_type,
        color=color,
        event_type=event_type,
        direction=direction,
        confidence=confidence,
        event_time=event_time,
        snapshot_path=snapshot_path,
        snapshot_bytes=snapshot_bytes,
        speed_kmh=speed_kmh,
    )


def parse_time_filters(args: Any) -> tuple[datetime | None, datetime | None, str | None]:
    """Parse optional from, to, and camera_id query params."""
    from_raw = args.get("from")
    to_raw = args.get("to")
    camera_id = args.get("camera_id")

    dt_from = parse_iso_utc(from_raw, "from") if from_raw else None
    dt_to = parse_iso_utc(to_raw, "to") if to_raw else None
    if dt_from and dt_to and dt_from > dt_to:
        raise ValidationError("Invalid date range", {"from": "'from' must be <= 'to'"})

    cam = camera_id.strip() if isinstance(camera_id, str) and camera_id.strip() else None
    return dt_from, dt_to, cam


def parse_events_query(args: Any) -> dict[str, Any]:
    """Validate query parameters for GET /api/events and /api/events/export."""
    errors: dict[str, str] = {}

    try:
        limit = int(args.get("limit", 50))
        if not (1 <= limit <= 500):
            errors["limit"] = "Must be between 1 and 500"
    except ValueError:
        limit = 50
        errors["limit"] = "Must be an integer"

    try:
        offset = int(args.get("offset", 0))
        if offset < 0:
            errors["offset"] = "Must be >= 0"
    except ValueError:
        offset = 0
        errors["offset"] = "Must be an integer"

    color = args.get("color")
    if color:
        color = color.strip().lower()
        if color not in CANONICAL_COLORS:
            errors["color"] = f"Must be one of {', '.join(CANONICAL_COLORS)}"
    else:
        color = None

    vehicle_type = args.get("type")
    if vehicle_type:
        vehicle_type = vehicle_type.strip().lower()
        if vehicle_type not in VALID_VEHICLE_TYPES:
            errors["type"] = f"Must be one of {', '.join(VALID_VEHICLE_TYPES)}"
    else:
        vehicle_type = None

    direction = args.get("direction")
    if direction:
        direction = direction.strip().lower()
        if direction not in VALID_DIRECTIONS:
            errors["direction"] = f"Must be one of {', '.join(VALID_DIRECTIONS)}"
    else:
        direction = None

    search_raw = args.get("search")
    search = search_raw.strip() if isinstance(search_raw, str) and search_raw.strip() else None

    sort_by = (args.get("sort_by") or "event_time").strip().lower()
    if sort_by not in VALID_SORT_FIELDS:
        errors["sort_by"] = f"Must be one of {', '.join(VALID_SORT_FIELDS)}"

    sort_dir = (args.get("sort_dir") or "desc").strip().lower()
    if sort_dir not in ("asc", "desc"):
        errors["sort_dir"] = "Must be 'asc' or 'desc'"

    dt_from, dt_to, camera_id = parse_time_filters(args)

    if errors:
        raise ValidationError("Invalid query parameters", errors)

    return {
        "limit": limit,
        "offset": offset,
        "color": color,
        "vehicle_type": vehicle_type,
        "direction": direction,
        "search": search,
        "sort_by": sort_by,
        "sort_dir": sort_dir,
        "dt_from": dt_from,
        "dt_to": dt_to,
        "camera_id": camera_id,
    }


def parse_timeseries_query(args: Any) -> dict[str, Any]:
    """Validate query parameters for GET /api/analytics/timeseries."""
    bucket = (args.get("bucket") or "hour").strip().lower()
    if bucket not in VALID_BUCKETS:
        raise ValidationError(
            "Invalid bucket parameter",
            {"bucket": f"Must be one of {', '.join(VALID_BUCKETS)}"},
        )
    dt_from, dt_to, camera_id = parse_time_filters(args)
    return {
        "bucket": bucket,
        "dt_from": dt_from,
        "dt_to": dt_to,
        "camera_id": camera_id,
    }


def validate_camera_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object")

    errors: dict[str, str] = {}
    camera_id = str(data.get("camera_id") or "").strip()
    if not camera_id or len(camera_id) > 64 or "/" in camera_id or ".." in camera_id:
        errors["camera_id"] = "Required safe string up to 64 characters"

    name = str(data.get("name") or "").strip()
    if not name or len(name) > 128:
        errors["name"] = "Required string up to 128 characters"

    location = str(data.get("location") or "").strip()[:255]
    rtsp_in = str(data.get("rtsp_input_path") or "vehicle").strip().strip("/") or "vehicle"
    rtsp_out = str(data.get("rtsp_output_path") or "annotated").strip().strip("/") or "annotated"

    if errors:
        raise ValidationError("Invalid camera payload", errors)

    return {
        "camera_id": camera_id,
        "name": name,
        "location": location,
        "rtsp_input_path": rtsp_in,
        "rtsp_output_path": rtsp_out,
    }


def validate_camera_config_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object")

    errors: dict[str, str] = {}
    line = data.get("line") if isinstance(data.get("line"), dict) else data
    speed = data.get("speed_calibration") if isinstance(data.get("speed_calibration"), dict) else {}

    x1 = _parse_float(line.get("x1_ratio", 0.0), "x1_ratio", min_val=0.0, max_val=1.0, errors=errors)
    y1 = _parse_float(line.get("y1_ratio", 0.55), "y1_ratio", min_val=0.0, max_val=1.0, errors=errors)
    x2 = _parse_float(line.get("x2_ratio", 1.0), "x2_ratio", min_val=0.0, max_val=1.0, errors=errors)
    y2 = _parse_float(line.get("y2_ratio", 0.55), "y2_ratio", min_val=0.0, max_val=1.0, errors=errors)

    dir_names = data.get("direction_names") if isinstance(data.get("direction_names"), dict) else {}
    dir_in = str(dir_names.get("in") or line.get("direction_in") or "in").strip()[:32] or "in"
    dir_out = str(dir_names.get("out") or line.get("direction_out") or "out").strip()[:32] or "out"

    anchor = str(data.get("anchor") or line.get("anchor") or "bottom_center").strip().lower()
    if anchor not in VALID_ANCHORS:
        errors["anchor"] = f"Must be one of {', '.join(VALID_ANCHORS)}"

    try:
        min_track_age = int(data.get("min_track_age", line.get("min_track_age", 4)))
        if min_track_age < 1 or min_track_age > 120:
            errors["min_track_age"] = "Must be between 1 and 120"
    except (TypeError, ValueError):
        min_track_age = 4
        errors["min_track_age"] = "Must be an integer"

    try:
        min_frames_per_side = int(data.get("min_frames_per_side", line.get("min_frames_per_side", 2)))
        if min_frames_per_side < 1 or min_frames_per_side > 60:
            errors["min_frames_per_side"] = "Must be between 1 and 60"
    except (TypeError, ValueError):
        min_frames_per_side = 2
        errors["min_frames_per_side"] = "Must be an integer"

    speed_enabled = bool(speed.get("enabled", False))
    line2_y = _parse_float(
        speed.get("line2_y_ratio", 0.75),
        "line2_y_ratio",
        min_val=0.05,
        max_val=0.95,
        errors=errors,
    )
    distance_m = _parse_float(
        speed.get("distance_meters", 15.0),
        "distance_meters",
        min_val=0.5,
        max_val=500.0,
        errors=errors,
    )

    if errors:
        raise ValidationError("Invalid camera configuration", errors)

    return {
        "line_config": {
            "x1_ratio": x1,
            "y1_ratio": y1,
            "x2_ratio": x2,
            "y2_ratio": y2,
            "direction_in": dir_in,
            "direction_out": dir_out,
            "anchor": anchor,
            "min_track_age": min_track_age,
            "min_frames_per_side": min_frames_per_side,
        },
        "speed_calibration": {
            "enabled": speed_enabled,
            "line2_y_ratio": line2_y,
            "distance_meters": distance_m,
        },
    }


def validate_alert_rule_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object")

    errors: dict[str, str] = {}
    name = str(data.get("name") or "").strip()
    if not name or len(name) > 128:
        errors["name"] = "Required string up to 128 characters"

    rule_type = str(data.get("rule_type") or "").strip().lower()
    if rule_type not in VALID_RULE_TYPES:
        errors["rule_type"] = f"Must be one of {', '.join(VALID_RULE_TYPES)}"

    threshold = _parse_float(data.get("threshold"), "threshold", min_val=0.1, max_val=100000.0, errors=errors)
    if threshold is None and "threshold" not in errors:
        errors["threshold"] = "Required positive number"

    raw_cam = data.get("camera_id")
    camera_id = raw_cam.strip() if isinstance(raw_cam, str) and raw_cam.strip() else None
    enabled = bool(data.get("enabled", True))

    if errors:
        raise ValidationError("Invalid alert rule", errors)

    return {
        "name": name,
        "rule_type": rule_type,
        "threshold": threshold,
        "camera_id": camera_id,
        "enabled": enabled,
    }


def validate_heartbeat_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object")

    errors: dict[str, str] = {}
    camera_id = str(data.get("camera_id") or "cam_1").strip()[:64]
    if not camera_id:
        errors["camera_id"] = "Required string"

    pipeline_mode = str(data.get("pipeline_mode") or "cv_fallback").strip().lower()[:32]
    fps = _parse_float(data.get("fps", 0.0), "fps", min_val=0.0, max_val=500.0, errors=errors) or 0.0
    try:
        queue_depth = max(0, int(data.get("queue_depth", 0)))
    except (TypeError, ValueError):
        queue_depth = 0
        errors["queue_depth"] = "Must be a non-negative integer"

    status = str(data.get("status") or "running").strip().lower()[:32]
    extra = data.get("extra") if isinstance(data.get("extra"), dict) else {}

    if errors:
        raise ValidationError("Invalid heartbeat payload", errors)

    return {
        "camera_id": camera_id,
        "pipeline_mode": pipeline_mode,
        "fps": round(fps, 2),
        "queue_depth": queue_depth,
        "status": status,
        "extra": extra,
    }
