"""Request validation and canonical vocabulary definitions."""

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


def validate_event_payload(data: Any) -> EventPayload:
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object")

    errors: dict[str, str] = {}

    camera_id = str(data.get("camera_id") or "cam_1").strip()
    if not camera_id or len(camera_id) > 64:
        errors["camera_id"] = "Must be a non-empty string up to 64 characters"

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

    # Accept 'color' (canonical) or 'vehicle_color' (legacy field name)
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

    raw_conf = data.get("confidence")
    confidence: float | None = None
    if raw_conf is not None:
        if isinstance(raw_conf, bool):
            errors["confidence"] = "Must be a float between 0.0 and 1.0"
        else:
            try:
                confidence = float(raw_conf)
                if not (0.0 <= confidence <= 1.0):
                    errors["confidence"] = "Must be between 0.0 and 1.0"
            except (TypeError, ValueError):
                errors["confidence"] = "Must be a float between 0.0 and 1.0"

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
    """Validate query parameters for GET /api/events."""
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

    dt_from, dt_to, camera_id = parse_time_filters(args)

    if errors:
        raise ValidationError("Invalid query parameters", errors)

    return {
        "limit": limit,
        "offset": offset,
        "color": color,
        "vehicle_type": vehicle_type,
        "direction": direction,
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
