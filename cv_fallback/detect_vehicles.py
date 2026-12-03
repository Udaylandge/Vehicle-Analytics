"""CPU fallback vehicle detection pipeline using OpenCV + YOLOv8 + ByteTrack.

Used on development machines or hosts without an NVIDIA GPU/DeepStream SDK.
Emits the exact same line-crossing event schema as deepstream/deepstream_app.py
and publishes a steady-FPS annotated H.264 stream to MediaMTX over RTSP/TCP.
"""

import os

# Must be set before importing cv2 so OpenCV's FFmpeg backend uses TCP for RTSP.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

import argparse
from collections import Counter
import json
import logging
from pathlib import Path
import queue
import subprocess
import threading
import time
from typing import Any

import cv2
from dotenv import load_dotenv
import requests
from ultralytics import YOLO

from crossing import (
    AsyncEventSender,
    LineCrossingTracker,
    SpeedEstimator,
    build_event_payload,
    classify_vehicle_color,
    encode_vehicle_snapshot,
)

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("cv_fallback")

REPO_ROOT = Path(__file__).resolve().parents[1]
RTSP_URL = os.getenv("RTSP_URL", "rtsp://127.0.0.1:8554/vehicle")
BACKEND_API_URL = os.getenv("BACKEND_API_URL", "http://127.0.0.1:8000/api/events")
CAMERA_ID = os.getenv("CAMERA_ID", "cam_1")
LINE_Y_RATIO = float(os.getenv("LINE_Y_RATIO", "0.55"))
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.25"))
MODEL_PATH = os.getenv("MODEL_PATH", "yolov8n.pt")
CV_DEVICE = os.getenv("CV_DEVICE", "cpu")
YOLO_IMGSZ = int(os.getenv("YOLO_IMGSZ", "416"))
OUTPUT_FPS = int(os.getenv("ANNOTATED_FPS", "15"))
COUNTING_LINE_CONFIG = Path(
    os.getenv("COUNTING_LINE_CONFIG", str(REPO_ROOT / "config" / "counting_line.json"))
)

VEHICLE_CLASSES = {1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}

TYPE_BOX_COLORS = {
    "car": (246, 130, 59),
    "motorcycle": (247, 85, 168),
    "bicycle": (180, 140, 40),
    "bus": (129, 185, 16),
    "truck": (22, 115, 249),
}


def resolve_annotated_rtsp_url() -> str | None:
    if "ANNOTATED_RTSP_URL" in os.environ:
        val = os.environ["ANNOTATED_RTSP_URL"].strip()
        if not val or val.lower() in ("none", "false", "off", "0"):
            return None
        return val
    push_flag = os.getenv("PUSH_ANNOTATED_RTSP", "true").strip().lower()
    if push_flag in ("false", "0", "no", "off"):
        return None
    return os.getenv("RTSP_OUTPUT_URL", "rtsp://127.0.0.1:8554/annotated").strip() or None


def derive_api_base(events_url: str) -> str:
    if "/api/events" in events_url:
        return events_url.split("/api/events", 1)[0].rstrip("/")
    return events_url.rstrip("/")


def load_pipeline_config(cfg_path: Path) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "line": {
            "x1_ratio": 0.0,
            "y1_ratio": LINE_Y_RATIO,
            "x2_ratio": 1.0,
            "y2_ratio": LINE_Y_RATIO,
        },
        "direction_names": {"in": "in", "out": "out"},
        "anchor": "bottom_center",
        "min_track_age": 4,
        "min_frames_per_side": 2,
        "speed_calibration": {
            "enabled": False,
            "line2_y_ratio": 0.75,
            "distance_meters": 15.0,
        },
    }
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw.get("line"), dict):
                cfg["line"].update(raw["line"])
            if isinstance(raw.get("direction_names"), dict):
                cfg["direction_names"].update(raw["direction_names"])
            for k in ("anchor", "min_track_age", "min_frames_per_side"):
                if k in raw:
                    cfg[k] = raw[k]
            if isinstance(raw.get("speed_calibration"), dict):
                cfg["speed_calibration"].update(raw["speed_calibration"])
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("unable to parse %s: %s", cfg_path, exc)
    return cfg


class RTSPReader:
    """Continuously drain RTSP frames in a background thread to avoid decoder lag."""

    def __init__(self, url: str):
        self.url = url
        self.cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.lock = threading.Lock()
        self.frame = None
        self.running = self.cap.isOpened()
        if self.running:
            threading.Thread(target=self._update, daemon=True).start()

    def _update(self) -> None:
        while self.running:
            ret, frame = self.cap.read()
            if ret:
                with self.lock:
                    self.frame = frame
            else:
                time.sleep(0.01)

    def read(self):
        with self.lock:
            if self.frame is None:
                return False, None
            return True, self.frame.copy()

    def release(self) -> None:
        self.running = False
        self.cap.release()


class RTSPWriter:
    """Non-blocking FFmpeg H.264 RTSP publisher with frame-drop slot, keepalive pacing, and auto-restart."""

    def __init__(self, output_url: str, width: int, height: int, fps: int = 15):
        self.output_url = output_url
        self.width = int(width)
        self.height = int(height)
        self.fps = max(1, int(fps))
        self._lock = threading.Lock()
        self._latest_raw: bytes | None = None
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread = threading.Thread(target=self._run, name="rtsp-ffmpeg-writer", daemon=True)
        self._thread.start()

    def _build_cmd(self) -> list[str]:
        return [
            "ffmpeg",
            "-y",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{self.width}x{self.height}",
            "-r",
            str(self.fps),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-pix_fmt",
            "yuv420p",
            "-g",
            str(self.fps),
            "-keyint_min",
            str(self.fps),
            "-bf",
            "0",
            "-f",
            "rtsp",
            "-rtsp_transport",
            "tcp",
            self.output_url,
        ]

    def _spawn(self) -> None:
        self._terminate_proc()
        logger.info(
            "starting FFmpeg annotated RTSP publisher -> %s (%dx%d @ %dfps)",
            self.output_url,
            self.width,
            self.height,
            self.fps,
        )
        self._proc = subprocess.Popen(
            self._build_cmd(),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _terminate_proc(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
        except OSError:
            pass
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None

    def write(self, frame) -> None:
        if self._stop.is_set():
            return
        if frame.shape[1] != self.width or frame.shape[0] != self.height:
            frame = cv2.resize(frame, (self.width, self.height))
        raw = frame.tobytes()
        # Overwrite single latest-frame slot so older frames drop automatically without blocking.
        with self._lock:
            self._latest_raw = raw

    def _run(self) -> None:
        interval = 1.0 / float(self.fps)
        next_tick = time.monotonic()
        while not self._stop.is_set():
            if self._proc is None or self._proc.poll() is not None:
                try:
                    self._spawn()
                    next_tick = time.monotonic()
                except OSError as exc:
                    logger.warning("failed spawning FFmpeg writer: %s", exc)
                    time.sleep(1.5)
                    continue

            with self._lock:
                raw = self._latest_raw

            if raw is None:
                time.sleep(0.02)
                continue

            if self._proc and self._proc.stdin and self._proc.poll() is None:
                try:
                    self._proc.stdin.write(raw)
                    self._proc.stdin.flush()
                except (BrokenPipeError, OSError):
                    logger.warning("FFmpeg RTSP pipe broke; restarting publisher")
                    self._terminate_proc()
                    time.sleep(1.0)
                    continue
            else:
                logger.warning("FFmpeg RTSP process exited; restarting")
                self._terminate_proc()
                time.sleep(1.0)
                continue

            next_tick += interval
            sleep_for = next_tick - time.monotonic()
            if sleep_for > 0:
                time.sleep(sleep_for)
            else:
                next_tick = time.monotonic()

    def close(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._terminate_proc()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="VehicleAnalytics CPU fallback detector")
    parser.add_argument("--no-display", action="store_true", help="Disable OpenCV preview window (headless)")
    parser.add_argument("--display", action="store_true", help="Force OpenCV preview window")
    parser.add_argument("--input", default=RTSP_URL, help="Input RTSP URL")
    parser.add_argument("--config", default=str(COUNTING_LINE_CONFIG), help="Path to counting_line.json")
    return parser.parse_args()


def _draw_overlay(
    frame,
    *,
    detections: list[dict[str, Any]],
    lc: dict[str, Any],
    dir_names: dict[str, str],
    speed_cfg: dict[str, Any],
    count_in: int,
    count_out: int,
    infer_fps: float,
):
    annotated = frame.copy()
    fh, fw = annotated.shape[:2]
    lx1, ly1 = int(fw * lc["x1_ratio"]), int(fh * lc["y1_ratio"])
    lx2, ly2 = int(fw * lc["x2_ratio"]), int(fh * lc["y2_ratio"])
    cv2.line(annotated, (lx1, ly1), (lx2, ly2), (0, 215, 255), 3)
    cv2.putText(
        annotated,
        f"COUNTING LINE ({dir_names['in'].upper()}/{dir_names['out'].upper()})",
        (12, max(min(ly1, ly2) - 10, 22)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (0, 215, 255),
        2,
    )

    if speed_cfg.get("enabled"):
        l2y = int(fh * float(speed_cfg.get("line2_y_ratio", 0.75)))
        cv2.line(annotated, (0, l2y), (fw, l2y), (244, 163, 0), 2)
        cv2.putText(
            annotated,
            f"SPEED LINE 2 ({speed_cfg.get('distance_meters', 15)}m EST)",
            (12, max(l2y - 8, 22)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (244, 163, 0),
            1,
        )

    for det in detections:
        x1, y1, x2, y2 = det["box"]
        ax, ay = det["anchor"]
        box_color = det["box_color"]
        label = det["label"]

        cv2.rectangle(annotated, (x1, y1), (x2, y2), box_color, 2)
        cv2.circle(annotated, (ax, ay), 4, (0, 0, 255), -1)
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(annotated, (x1, max(y1 - th - 10, 0)), (x1 + tw + 10, y1), (15, 23, 42), -1)
        cv2.rectangle(annotated, (x1, max(y1 - th - 10, 0)), (x1 + tw + 10, y1), box_color, 1)
        cv2.putText(
            annotated,
            label,
            (x1 + 5, max(y1 - 5, 12)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (248, 250, 252),
            1,
        )

    cv2.rectangle(annotated, (10, 10), (330, 92), (15, 23, 42), -1)
    cv2.rectangle(annotated, (10, 10), (330, 92), (56, 189, 248), 2)
    cv2.putText(
        annotated,
        f"TOTAL: {count_in + count_out}  ({infer_fps:.1f} DET FPS)",
        (22, 38),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.56,
        (248, 250, 252),
        2,
    )
    cv2.putText(
        annotated,
        f"{dir_names['in'].upper()}: {count_in}  |  {dir_names['out'].upper()}: {count_out}",
        (22, 72),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.56,
        (52, 211, 153),
        2,
    )
    return annotated


def main() -> None:
    args = _parse_args()
    display_window = False if args.no_display else (
        True if args.display else os.getenv("DISPLAY_WINDOW", "false").lower() == "true"
    )
    input_url = args.input
    annotated_url = resolve_annotated_rtsp_url()
    api_base = derive_api_base(BACKEND_API_URL)
    health_url = os.getenv("BACKEND_HEALTH_URL", f"{api_base}/api/health/detector")
    cfg_url = f"{api_base}/api/cameras/{CAMERA_ID}/config"

    model = YOLO(MODEL_PATH)
    reader = RTSPReader(input_url)

    retries = 0
    while not reader.running and retries < 15:
        retries += 1
        logger.info("waiting for RTSP stream %s (%d/15)...", input_url, retries)
        time.sleep(2)
        reader = RTSPReader(input_url)

    if not reader.running:
        logger.error("cannot connect to RTSP stream %s", input_url)
        return

    cfg = load_pipeline_config(Path(args.config))
    sender = AsyncEventSender(BACKEND_API_URL)
    sender.start()

    state_lock = threading.Lock()
    cfg_state = dict(cfg)
    shared = {
        "detections": [],
        "count_in": 0,
        "count_out": 0,
        "infer_fps": 0.0,
    }
    stop_event = threading.Event()

    def _sync_worker() -> None:
        sess = requests.Session()
        last_hb = 0.0
        last_cfg = 0.0
        while not stop_event.is_set():
            now = time.monotonic()
            if now - last_hb >= 5.0:
                last_hb = now
                with state_lock:
                    fps_val = shared["infer_fps"]
                try:
                    sess.post(
                        health_url,
                        json={
                            "camera_id": CAMERA_ID,
                            "pipeline_mode": "cv_fallback",
                            "fps": round(fps_val, 2),
                            "queue_depth": sender.queue.qsize(),
                            "status": "running",
                        },
                        timeout=1.5,
                    )
                except requests.RequestException:
                    pass
            if now - last_cfg >= 10.0:
                last_cfg = now
                try:
                    res = sess.get(cfg_url, timeout=1.5)
                    if res.ok:
                        remote = res.json()
                        with state_lock:
                            cfg_state["line"].update(remote.get("line") or {})
                            cfg_state["direction_names"].update(remote.get("direction_names") or {})
                            cfg_state["anchor"] = remote.get("anchor", cfg_state["anchor"])
                            cfg_state["min_track_age"] = int(remote.get("min_track_age", cfg_state["min_track_age"]))
                            cfg_state["min_frames_per_side"] = int(remote.get("min_frames_per_side", cfg_state["min_frames_per_side"]))
                            cfg_state["speed_calibration"].update(remote.get("speed_calibration") or {})
                except (requests.RequestException, ValueError):
                    pass
            stop_event.wait(1.0)
        sess.close()

    def _inference_worker() -> None:
        crossing = LineCrossingTracker(
            x1_ratio=cfg_state["line"]["x1_ratio"],
            y1_ratio=cfg_state["line"]["y1_ratio"],
            x2_ratio=cfg_state["line"]["x2_ratio"],
            y2_ratio=cfg_state["line"]["y2_ratio"],
            min_track_age=cfg_state["min_track_age"],
            min_frames_per_side=cfg_state["min_frames_per_side"],
        )
        speed_est = SpeedEstimator(
            enabled=bool(cfg_state["speed_calibration"].get("enabled", False)),
            line1_y_ratio=float(cfg_state["line"]["y1_ratio"]),
            line2_y_ratio=float(cfg_state["speed_calibration"].get("line2_y_ratio", 0.75)),
            distance_meters=float(cfg_state["speed_calibration"].get("distance_meters", 15.0)),
        )
        color_history: dict[int, list[str]] = {}
        local_in = 0
        local_out = 0
        frames_done = 0
        win_start = time.monotonic()
        fps_now = 0.0

        while not stop_event.is_set():
            ret, frame = reader.read()
            if not ret:
                time.sleep(0.02)
                continue

            fh, fw = frame.shape[:2]
            with state_lock:
                lc = dict(cfg_state["line"])
                anchor_mode = cfg_state["anchor"]
                sp = dict(cfg_state["speed_calibration"])
                crossing.configure(
                    x1_ratio=lc["x1_ratio"],
                    y1_ratio=lc["y1_ratio"],
                    x2_ratio=lc["x2_ratio"],
                    y2_ratio=lc["y2_ratio"],
                    min_track_age=cfg_state["min_track_age"],
                    min_frames_per_side=cfg_state["min_frames_per_side"],
                )
                speed_est.configure(
                    enabled=bool(sp.get("enabled", False)),
                    line1_y_ratio=float(lc["y1_ratio"]),
                    line2_y_ratio=float(sp.get("line2_y_ratio", 0.75)),
                    distance_meters=float(sp.get("distance_meters", 15.0)),
                )

            results = model.track(
                frame,
                classes=list(VEHICLE_CLASSES.keys()),
                conf=CONFIDENCE_THRESHOLD,
                imgsz=YOLO_IMGSZ,
                device=CV_DEVICE,
                tracker="bytetrack.yaml",
                persist=True,
                verbose=False,
            )

            next_dets: list[dict[str, Any]] = []
            boxes_obj = results[0].boxes
            if boxes_obj is not None and boxes_obj.id is not None:
                boxes = boxes_obj.xyxy.cpu().numpy().astype(int)
                track_ids = boxes_obj.id.cpu().numpy().astype(int)
                class_ids = boxes_obj.cls.cpu().numpy().astype(int)
                confs = boxes_obj.conf.cpu().numpy()

                for box, tid, cid, conf in zip(boxes, track_ids, class_ids, confs):
                    x1, y1, x2, y2 = [int(v) for v in box]
                    ax = (x1 + x2) // 2
                    ay = y2 if anchor_mode == "bottom_center" else (y1 + y2) // 2
                    v_type = VEHICLE_CLASSES.get(int(cid), "other")

                    if len(color_history.get(int(tid), [])) < 5:
                        detected_c = classify_vehicle_color(frame[max(0, y1) : y2, max(0, x1) : x2])
                        if detected_c != "other":
                            color_history.setdefault(int(tid), []).append(detected_c)

                    v_color = (
                        Counter(color_history[int(tid)]).most_common(1)[0][0]
                        if color_history.get(int(tid))
                        else "other"
                    )

                    est_speed = speed_est.update(int(tid), ay, fh)
                    direction = crossing.update(int(tid), ay, fh, cx=ax, frame_width=fw)
                    if direction is not None:
                        if direction == "in":
                            local_in += 1
                        else:
                            local_out += 1
                        snap_b64 = encode_vehicle_snapshot(frame, (x1, y1, x2, y2))
                        payload = build_event_payload(
                            camera_id=CAMERA_ID,
                            track_id=int(tid),
                            vehicle_type=v_type,
                            color=v_color,
                            direction=direction,
                            confidence=float(conf),
                            snapshot_b64=snap_b64,
                            speed_kmh=est_speed,
                        )
                        logger.info("line_cross track_id=%s type=%s color=%s dir=%s", tid, v_type, v_color, direction)
                        sender.enqueue(payload)

                    box_color = (
                        (16, 185, 129)
                        if crossing.is_counted(int(tid))
                        else TYPE_BOX_COLORS.get(v_type, (0, 255, 0))
                    )
                    speed_txt = f" | ~{est_speed:.0f}km/h" if est_speed is not None else ""
                    next_dets.append(
                        {
                            "box": (x1, y1, x2, y2),
                            "anchor": (ax, ay),
                            "box_color": box_color,
                            "label": f"#{tid} {v_type.upper()} | {v_color}{speed_txt}",
                        }
                    )

            frames_done += 1
            now_m = time.monotonic()
            if now_m - win_start >= 1.0:
                fps_now = frames_done / (now_m - win_start)
                frames_done = 0
                win_start = now_m

            with state_lock:
                shared["detections"] = next_dets
                shared["count_in"] = local_in
                shared["count_out"] = local_out
                shared["infer_fps"] = fps_now

    threading.Thread(target=_sync_worker, name="cv-health-sync", daemon=True).start()
    threading.Thread(target=_inference_worker, name="cv-inference", daemon=True).start()

    writer: RTSPWriter | None = None
    logger.info(
        "CPU fallback running on %s (device=%s, annotated_rtsp=%s, display=%s)",
        input_url,
        CV_DEVICE,
        annotated_url or "disabled",
        display_window,
    )
    frame_period = 1.0 / float(max(1, OUTPUT_FPS))
    try:
        while True:
            t_start = time.monotonic()
            ret, frame = reader.read()
            if not ret:
                time.sleep(0.02)
                continue

            fh, fw = frame.shape[:2]
            if annotated_url and writer is None:
                writer = RTSPWriter(annotated_url, fw, fh, fps=OUTPUT_FPS)

            with state_lock:
                lc = dict(cfg_state["line"])
                dir_names = dict(cfg_state["direction_names"])
                sp = dict(cfg_state["speed_calibration"])
                dets = list(shared["detections"])
                c_in = shared["count_in"]
                c_out = shared["count_out"]
                i_fps = shared["infer_fps"]

            annotated = _draw_overlay(
                frame,
                detections=dets,
                lc=lc,
                dir_names=dir_names,
                speed_cfg=sp,
                count_in=c_in,
                count_out=c_out,
                infer_fps=i_fps,
            )

            if writer is not None:
                writer.write(annotated)

            if display_window:
                cv2.imshow("Vehicle Analytics - CPU Fallback", annotated)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

            elapsed = time.monotonic() - t_start
            if elapsed < frame_period:
                time.sleep(frame_period - elapsed)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        reader.release()
        if writer is not None:
            writer.close()
        sender.stop()
        if display_window:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
