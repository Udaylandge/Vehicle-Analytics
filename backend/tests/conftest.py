"""Pytest fixtures providing an isolated Flask app backed by an in-memory store."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import json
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
            if "VALUES (%s, %s, %s, %s, 'line_cross'" in sql:
                cam, tid, vtype, color, direction, conf, etime, speed_kmh = params
                etype = "line_cross"
                snap = None
            else:
                cam, tid, vtype, color, etype, direction, conf, etime, snap, speed_kmh = params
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
                    "snapshot_path": snap,
                    "speed_kmh": speed_kmh,
                }
                self.store["event_keys"].add(key)
                self.store["events"].append(row)
                self._result = [row]
        elif sql.startswith("INSERT INTO vehicle_counts"):
            cdate, cam, vtype = params
            key = (cdate, cam, vtype)
            self.store["counts"][key] = self.store["counts"].get(key, 0) + 1
            self._result = []
        elif sql.startswith("INSERT INTO detector_heartbeats"):
            cam, mode, fps, qd, status, extra_json, ts = params
            self.store["heartbeats"][cam] = {
                "camera_id": cam,
                "pipeline_mode": mode,
                "fps": fps,
                "queue_depth": qd,
                "status": status,
                "extra": json.loads(extra_json),
                "last_heartbeat": ts,
            }
            self._result = []
        elif "FROM detector_heartbeats WHERE camera_id = %s" in sql:
            cam = params[0]
            hb = self.store["heartbeats"].get(cam)
            self._result = [hb] if hb else []
        elif "SELECT MAX(event_time) AS last_event_time FROM vehicle_events" in sql:
            cam = params[0]
            rows = [r for r in self.store["events"] if r["camera_id"] == cam]
            max_t = max((r["event_time"] for r in rows), default=None)
            self._result = [{"last_event_time": max_t}]
        elif "FROM cameras c LEFT JOIN vehicle_events" in sql:
            res = []
            for cam in sorted(self.store["cameras"].values(), key=lambda c: c["camera_id"]):
                cnt = sum(1 for e in self.store["events"] if e["camera_id"] == cam["camera_id"])
                res.append({**cam, "event_count": cnt})
            self._result = res
        elif "SELECT camera_id, line_config, speed_calibration FROM cameras WHERE camera_id = %s" in sql:
            cam = self.store["cameras"].get(params[0])
            self._result = [cam] if cam else []
        elif sql.startswith("INSERT INTO cameras"):
            if "VALUES (%s, %s, %s::jsonb, %s::jsonb)" in sql:
                cid, name, line_json, speed_json = params
                existing = self.store["cameras"].get(cid, {})
                row = {
                    "camera_id": cid,
                    "name": existing.get("name", name),
                    "location": existing.get("location", ""),
                    "rtsp_input_path": existing.get("rtsp_input_path", "vehicle"),
                    "rtsp_output_path": existing.get("rtsp_output_path", "annotated"),
                    "status": "active",
                    "line_config": json.loads(line_json),
                    "speed_calibration": json.loads(speed_json),
                }
                self.store["cameras"][cid] = row
                self._result = [row]
            else:
                cid, name, loc, r_in, r_out = params
                existing = self.store["cameras"].get(cid, {})
                row = {
                    "camera_id": cid,
                    "name": name,
                    "location": loc,
                    "rtsp_input_path": r_in,
                    "rtsp_output_path": r_out,
                    "status": "active",
                    "line_config": existing.get("line_config", {}),
                    "speed_calibration": existing.get("speed_calibration", {}),
                }
                self.store["cameras"][cid] = row
                self._result = [row]
        elif "SELECT rtsp_input_path, rtsp_output_path FROM cameras WHERE camera_id = %s" in sql:
            cam = self.store["cameras"].get(params[0])
            self._result = [cam] if cam else []
        elif "FROM alert_rules" in sql and sql.startswith("SELECT"):
            cam = params[0]
            self._result = [
                r for r in self.store["alert_rules"] if r["camera_id"] is None or r["camera_id"] == cam
            ]
        elif sql.startswith("INSERT INTO alert_rules"):
            cam, name, rtype, thresh, enabled = params
            self.store["next_rule_id"] += 1
            row = {
                "id": self.store["next_rule_id"],
                "camera_id": cam,
                "name": name,
                "rule_type": rtype,
                "threshold": thresh,
                "enabled": enabled,
                "created_at": datetime.now(timezone.utc),
            }
            self.store["alert_rules"].append(row)
            self._result = [row]
        elif sql.startswith("UPDATE alert_rules"):
            rid = params[-1]
            target = next((r for r in self.store["alert_rules"] if r["id"] == rid), None)
            if not target:
                self._result = []
            else:
                set_part = sql.split("SET ", 1)[1].split(" WHERE ", 1)[0]
                for assign, val in zip([c.strip() for c in set_part.split(",")], params[:-1]):
                    col = assign.split("=")[0].strip()
                    target[col] = val
                self._result = [dict(target)]
        elif sql.startswith("DELETE FROM alert_rules"):
            rid = params[0]
            before = len(self.store["alert_rules"])
            self.store["alert_rules"] = [r for r in self.store["alert_rules"] if r["id"] != rid]
            self._result = [{"id": rid}] if len(self.store["alert_rules"]) < before else []
        elif "COUNT(*) FILTER (WHERE event_time >= %s)" in sql:
            since, cam = params
            rows = [r for r in self.store["events"] if r["camera_id"] == cam]
            cnt = sum(1 for r in rows if r["event_time"] >= since)
            max_t = max((r["event_time"] for r in rows), default=None)
            self._result = [{"last_min_count": cnt, "last_event_time": max_t}]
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
        elif "AVG(speed_kmh) AS avg_kmh" in sql:
            rows = self._filter_events(sql, params)
            speeds = [r["speed_kmh"] for r in rows if r.get("speed_kmh") is not None]
            self._result = [
                {
                    "avg_kmh": (sum(speeds) / len(speeds)) if speeds else None,
                    "max_kmh": max(speeds) if speeds else None,
                    "samples": len(speeds),
                }
            ]
        elif "SELECT id, event_time, speed_kmh FROM vehicle_events" in sql:
            rows = self._filter_events(sql, params)
            self._result = sorted(rows, key=lambda r: r["event_time"])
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
        elif "FROM vehicle_events" in sql and "ORDER BY " in sql:
            if "LIMIT %s OFFSET %s" in sql:
                filter_params = params[:-2]
                limit, offset = params[-2], params[-1]
            else:
                filter_params = params
                limit, offset = 5000 if "LIMIT 5000" in sql else 25, 0
            rows = self._filter_events(sql, filter_params)
            order_part = sql.split("ORDER BY ", 1)[1].split(" LIMIT ")[0].split(",")[0].strip()
            parts = order_part.split()
            col = parts[0]
            rev = len(parts) > 1 and parts[1].upper() == "DESC"
            rows = sorted(
                rows,
                key=lambda r: (r.get(col) is not None, r.get(col) or 0, r["id"]),
                reverse=rev,
            )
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
            elif cond == "CAST(track_id AS TEXT) ILIKE %s":
                needle = val.strip("%").lower()
                rows = [r for r in rows if needle in str(r["track_id"]).lower()]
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
        self.store = {
            "vehicles": {},
            "events": [],
            "event_keys": set(),
            "counts": {},
            "heartbeats": {},
            "cameras": {
                "cam_1": {
                    "camera_id": "cam_1",
                    "name": "Sector-01 Main Gate",
                    "location": "Primary Traffic Corridor",
                    "rtsp_input_path": "vehicle",
                    "rtsp_output_path": "annotated",
                    "status": "active",
                    "line_config": {},
                    "speed_calibration": {},
                }
            },
            "alert_rules": [
                {
                    "id": 1,
                    "camera_id": None,
                    "name": "High Flow Rate",
                    "rule_type": "high_flow_rate",
                    "threshold": 30.0,
                    "enabled": True,
                    "created_at": datetime.now(timezone.utc),
                },
                {
                    "id": 2,
                    "camera_id": None,
                    "name": "Detector Offline",
                    "rule_type": "detector_offline",
                    "threshold": 20.0,
                    "enabled": True,
                    "created_at": datetime.now(timezone.utc),
                },
            ],
            "next_id": 0,
            "next_rule_id": 2,
        }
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
def client(fake_pool, tmp_path):
    settings = Settings(
        cors_origins=("http://localhost:5173",),
        mediamtx_api_url="http://127.0.0.1:19997",
        media_dir=tmp_path / "media",
        counting_line_config_path=tmp_path / "counting_line.json",
    )
    app = create_app(settings=settings, db_pool=fake_pool)
    app.config["TESTING"] = True
    return app.test_client()
