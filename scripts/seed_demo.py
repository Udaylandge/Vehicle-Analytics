"""Seed realistic 24-hour crossing events against the running backend for demos/UI checks."""

from datetime import datetime, timedelta, timezone
import os
import random
import sys
import requests

API_URL = os.getenv("BACKEND_API_URL", "http://127.0.0.1:8000/api/events")
CAMERA_ID = os.getenv("CAMERA_ID", "cam_1")

COLORS = ["white", "silver", "black", "gray", "blue", "red", "green", "yellow", "orange", "brown"]
TYPES = ["car", "car", "car", "car", "truck", "bus", "motorcycle", "van"]
DIRECTIONS = ["in", "in", "out"]


def main() -> int:
    now = datetime.now(timezone.utc)
    base_track = int(now.timestamp() * 10) % 900000
    created = 0

    for idx in range(48):
        if idx >= 40:
            delta = timedelta(minutes=(48 - idx))
        else:
            delta = timedelta(hours=random.uniform(0.2, 23.5))
        ts = now - delta
        payload = {
            "camera_id": CAMERA_ID,
            "track_id": base_track + idx,
            "vehicle_type": random.choice(TYPES),
            "color": random.choice(COLORS),
            "event_type": "line_cross",
            "direction": random.choice(DIRECTIONS),
            "confidence": round(random.uniform(0.74, 0.98), 2),
            "speed_kmh": round(random.uniform(24.0, 68.0), 1),
            "event_time": ts.isoformat().replace("+00:00", "Z"),
        }
        try:
            resp = requests.post(API_URL, json=payload, timeout=3)
            if 200 <= resp.status_code < 300:
                created += 1
            else:
                print(f"HTTP {resp.status_code}: {resp.text}", file=sys.stderr)
        except requests.RequestException as exc:
            print(f"Error reaching {API_URL}: {exc}", file=sys.stderr)
            return 1

    print(f"Seeded {created} vehicle crossing events to {API_URL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
