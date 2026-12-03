"""Pytest fixtures providing an isolated Flask app backed by an in-memory store."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sys

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from app.config import Settings


class FakeCursor:
    def __init__(self, store: dict):
        self.store = store
        self._result = []
        self._idx = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query: str, params=None):
        params = list(params or [])
        sql = " ".join(query.split())

        if sql == "SELECT 1;":
            self._result = [(1,)]
        elif sql.startswith("INSERT INTO vehicles"):
            cam, tid, vtype, color, first_seen, last_seen = params
            self.store["vehicles"][(cam, tid)] = {
                "camera_id": cam,
                "track_id": tid,
                "vehicle_type": vtype,
                "color": color,
                "first_seen": first_seen,
                "last_seen": last_seen,
            }
            self._result = []
        elif sql.startswith("INSERT INTO vehicle_events"):
            cam, tid, vtype, color, etype, direction, conf, etime = params
            key = (cam, tid, etype)
            if key in self.store["event_keys"]:
                self._result = []
            else:
                self.store["next_id"] += 1
                row = {
                    "id": self.store["next_id"],
                    "camera_id": cam,
                    "track_id": tid,
                    "vehicle_type": vtype,
                    "color": color,
                    "event_type": etype,
                    "direction": direction,
                    "confidence": conf,
                    "event_time": etime,
                }
                self.store["event_keys"].add(key)
                self.store["events"].append(row)
                self._result = [row]
        elif sql.startswith("INSERT INTO vehicle_counts"):
            cdate, cam, vtype = params
            key = (cdate, cam, vtype)
            self.store["counts"][key] = self.store["counts"].get(key, 0) + 1
            self._result = []
        elif sql.startswith("SELECT COUNT(*) AS total FROM vehicle_events"):
            rows = self._filter_events(sql, params)
            self._result = [{"total": len(rows)}]
        elif "FROM vehicle_events" in sql and "GROUP BY vehicle_type" in sql:
            rows = self._filter_events(sql, params)
            counts = {}
            for r in rows:
                counts[r["vehicle_type"]] = counts.get(r["vehicle_type"], 0) + 1
            self._result = sorted(
                [{"vehicle_type": k, "count": v} for k, v in counts.items()],
                key=lambda x: (-x["count"], x["vehicle_type"]),
            )
        elif "FROM vehicle_events" in sql and "GROUP BY color" in sql:
            rows = self._filter_events(sql, params)
            counts = {}
            for r in rows:
                counts[r["color"]] = counts.get(r["color"], 0) + 1
            self._result = sorted(
                [{"color": k, "count": v} for k, v in counts.items()],
                key=lambda x: (-x["count"], x["color"]),
            )
        elif "FROM vehicle_events" in sql and "GROUP BY direction" in sql:
            rows = self._filter_events(sql, params)
            counts = {}
            for r in rows:
                counts[r["direction"]] = counts.get(r["direction"], 0) + 1
            self._result = sorted(
                [{"direction": k, "count": v} for k, v in counts.items()],
                key=lambda x: (-x["count"], x["direction"]),
            )
        elif "DATE_TRUNC(%s, event_time AT TIME ZONE 'UTC')" in sql:
            bucket = params[0]
            rows = self._filter_events(sql, params[1:])
            buckets = {}
            for r in rows:
                dt = r["event_time"].astimezone(timezone.utc)
                if bucket == "minute":
                    ts = dt.replace(second=0, microsecond=0)
                elif bucket == "hour":
                    ts = dt.replace(minute=0, second=0, microsecond=0)
                else:
                    ts = dt.replace(hour=0, minute=0, second=0, microsecond=0)
                entry = buckets.setdefault(
                    ts, {"bucket_ts": ts, "count": 0, "in_count": 0, "out_count": 0}
                )
                entry["count"] += 1
                if r["direction"] == "in":
                    entry["in_count"] += 1
                elif r["direction"] == "out":
                    entry["out_count"] += 1
            self._result = sorted(buckets.values(), key=lambda x: x["bucket_ts"])
        elif "FROM vehicle_events" in sql and "ORDER BY event_time DESC, id DESC" in sql:
            if "LIMIT %s OFFSET %s" in sql:
                filter_params = params[:-2]
                limit, offset = params[-2], params[-1]
            else:
                filter_params = params
                limit, offset = 25, 0
            rows = self._filter_events(sql, filter_params)
            rows = sorted(rows, key=lambda r: (r["event_time"], r["id"]), reverse=True)
            self._result = rows[offset : offset + limit]
        else:
            raise AssertionError(f"Unexpected SQL in FakeCursor: {sql}")

        self._idx = 0

    def _filter_events(self, sql: str, params: list) -> list[dict]:
        rows = list(self.store["events"])
        if "WHERE " not in sql:
            return rows

        where_part = sql.split("WHERE ", 1)[1]
        for tail in (" GROUP BY ", " ORDER BY ", ";"):
            if tail in where_part:
                where_part = where_part.split(tail, 1)[0]

        conditions = [c.strip() for c in where_part.split(" AND ")]
        for cond, val in zip(conditions, params):
            if cond == "camera_id = %s":
                rows = [r for r in rows if r["camera_id"] == val]
            elif cond == "color = %s":
                rows = [r for r in rows if r["color"] == val]
            elif cond == "vehicle_type = %s":
                rows = [r for r in rows if r["vehicle_type"] == val]
            elif cond == "direction = %s":
                rows = [r for r in rows if r["direction"] == val]
            elif cond == "event_time >= %s":
                rows = [r for r in rows if r["event_time"] >= val]
            elif cond == "event_time <= %s":
                rows = [r for r in rows if r["event_time"] <= val]
        return rows

    def fetchone(self):
        if self._idx >= len(self._result):
            return None
        row = self._result[self._idx]
        self._idx += 1
        return row

    def fetchall(self):
        rest = self._result[self._idx :]
        self._idx = len(self._result)
        return rest


class FakeConn:
    def __init__(self, store: dict):
        self.store = store
        self.closed = False

    def cursor(self, cursor_factory=None):
        return FakeCursor(self.store)

    def commit(self):
        pass

    def rollback(self):
        pass


class FakeDatabasePool:
    def __init__(self):
        self.store = {"vehicles": {}, "events": [], "event_keys": set(), "counts": {}, "next_id": 0}
        self.healthy = True

    @contextmanager
    def connection(self):
        yield FakeConn(self.store)

    def ping(self) -> bool:
        if not self.healthy:
            raise RuntimeError("db down")
        return True


@pytest.fixture()
def fake_pool():
    return FakeDatabasePool()


@pytest.fixture()
def client(fake_pool):
    settings = Settings(cors_origins=("http://localhost:5173",))
    app = create_app(settings=settings, db_pool=fake_pool)
    app.config["TESTING"] = True
    return app.test_client()
