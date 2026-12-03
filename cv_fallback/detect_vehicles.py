"""CPU fallback vehicle detection pipeline using OpenCV + YOLOv8 + ByteTrack.

Used on development machines or hosts without an NVIDIA GPU/DeepStream SDK.
Emits the exact same line-crossing event schema as deepstream/deepstream_app.py.
"""

import os

# Must be set before importing cv2 so OpenCV's FFmpeg backend uses TCP for RTSP.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

from collections import Counter
import logging
import subprocess
import threading
import time

import cv2
from dotenv import load_dotenv
from ultralytics import YOLO

from crossing import (
    AsyncEventSender,
    LineCrossingTracker,
    build_event_payload,
    classify_vehicle_color,
)

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("cv_fallback")

RTSP_URL = os.getenv("RTSP_URL", "rtsp://127.0.0.1:8554/vehicle")
RTSP_OUTPUT_URL = os.getenv("RTSP_OUTPUT_URL", "rtsp://127.0.0.1:8554/annotated")
PUSH_ANNOTATED_RTSP = os.getenv("PUSH_ANNOTATED_RTSP", "false").lower() == "true"
DISPLAY_WINDOW = os.getenv("DISPLAY_WINDOW", "false").lower() == "true"
BACKEND_API_URL = os.getenv("BACKEND_API_URL", "http://127.0.0.1:8000/api/events")
CAMERA_ID = os.getenv("CAMERA_ID", "cam_1")
LINE_Y_RATIO = float(os.getenv("LINE_Y_RATIO", "0.55"))
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.25"))
MODEL_PATH = os.getenv("MODEL_PATH", "yolov8n.pt")
CV_DEVICE = os.getenv("CV_DEVICE", "cpu")

VEHICLE_CLASSES = {1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}

TYPE_BOX_COLORS = {
    "car": (246, 130, 59),
    "motorcycle": (247, 85, 168),
    "bicycle": (180, 140, 40),
    "bus": (129, 185, 16),
    "truck": (22, 115, 249),
}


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
    """Push annotated BGR frames to MediaMTX via an FFmpeg H.264 pipe."""

    def __init__(self, output_url: str, width: int, height: int, fps: int = 20):
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{width}x{height}",
            "-r",
            str(fps),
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
            str(fps),
            "-f",
            "rtsp",
            "-rtsp_transport",
            "tcp",
            output_url,
        ]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def write(self, frame) -> None:
        if self.proc.stdin and self.proc.poll() is None:
            try:
                self.proc.stdin.write(frame.tobytes())
            except BrokenPipeError:
                logger.warning("FFmpeg RTSP output pipe closed")

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.terminate()
        self.proc.wait(timeout=3)


def main() -> None:
    model = YOLO(MODEL_PATH)
    reader = RTSPReader(RTSP_URL)

    # Retry briefly if MediaMTX/FFmpeg feeder is still starting up in Docker.
    retries = 0
    while not reader.running and retries < 15:
        retries += 1
        logger.info("waiting for RTSP stream %s (%d/15)...", RTSP_URL, retries)
        time.sleep(2)
        reader = RTSPReader(RTSP_URL)

    if not reader.running:
        logger.error("cannot connect to RTSP stream %s", RTSP_URL)
        return

    sender = AsyncEventSender(BACKEND_API_URL)
    sender.start()
    crossing = LineCrossingTracker(line_y_ratio=LINE_Y_RATIO)

    color_history: dict[int, list[str]] = {}
    count_in, count_out = 0, 0
    writer: RTSPWriter | None = None

    logger.info("CPU fallback running on %s (device=%s)", RTSP_URL, CV_DEVICE)
    try:
        while True:
            ret, frame = reader.read()
            if not ret:
                time.sleep(0.02)
                continue

            fh, fw = frame.shape[:2]
            if PUSH_ANNOTATED_RTSP and writer is None:
                writer = RTSPWriter(RTSP_OUTPUT_URL, fw, fh)

            line_y = int(fh * LINE_Y_RATIO)
            cv2.line(frame, (0, line_y), (fw, line_y), (0, 215, 255), 3)
            cv2.putText(
                frame,
                "COUNTING BOUNDARY",
                (12, max(line_y - 10, 20)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (0, 215, 255),
                2,
            )

            results = model.track(
                frame,
                classes=list(VEHICLE_CLASSES.keys()),
                conf=CONFIDENCE_THRESHOLD,
                device=CV_DEVICE,
                tracker="bytetrack.yaml",
                persist=True,
                verbose=False,
            )

            boxes_obj = results[0].boxes
            if boxes_obj is not None and boxes_obj.id is not None:
                boxes = boxes_obj.xyxy.cpu().numpy().astype(int)
                track_ids = boxes_obj.id.cpu().numpy().astype(int)
                class_ids = boxes_obj.cls.cpu().numpy().astype(int)
                confs = boxes_obj.conf.cpu().numpy()

                for box, tid, cid, conf in zip(boxes, track_ids, class_ids, confs):
                    x1, y1, x2, y2 = box
                    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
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

                    box_color = (
                        (16, 185, 129)
                        if crossing.is_counted(int(tid))
                        else TYPE_BOX_COLORS.get(v_type, (0, 255, 0))
                    )
                    cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, 2)
                    cv2.circle(frame, (cx, cy), 4, (0, 0, 255), -1)

                    label = f"#{tid} {v_type.upper()} | {v_color}"
                    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
                    cv2.rectangle(frame, (x1, max(y1 - th - 10, 0)), (x1 + tw + 10, y1), (15, 23, 42), -1)
                    cv2.rectangle(frame, (x1, max(y1 - th - 10, 0)), (x1 + tw + 10, y1), box_color, 1)
                    cv2.putText(
                        frame,
                        label,
                        (x1 + 5, max(y1 - 5, 12)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.5,
                        (248, 250, 252),
                        1,
                    )

                    direction = crossing.update(int(tid), cy, fh)
                    if direction is not None:
                        if direction == "in":
                            count_in += 1
                        else:
                            count_out += 1
                        payload = build_event_payload(
                            camera_id=CAMERA_ID,
                            track_id=int(tid),
                            vehicle_type=v_type,
                            color=v_color,
                            direction=direction,
                            confidence=float(conf),
                        )
                        logger.info("line_cross %s", payload)
                        sender.enqueue(payload)

            cv2.rectangle(frame, (10, 10), (285, 88), (15, 23, 42), -1)
            cv2.rectangle(frame, (10, 10), (285, 88), (56, 189, 248), 2)
            cv2.putText(
                frame,
                f"TOTAL CROSSED: {count_in + count_out}",
                (22, 36),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (248, 250, 252),
                2,
            )
            cv2.putText(
                frame,
                f"IN: {count_in}   |   OUT: {count_out}",
                (22, 68),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (52, 211, 153),
                2,
            )

            if writer is not None:
                writer.write(frame)

            if DISPLAY_WINDOW:
                cv2.imshow("Vehicle Analytics - CPU Fallback", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    except KeyboardInterrupt:
        pass
    finally:
        reader.release()
        if writer is not None:
            writer.close()
        sender.stop()
        if DISPLAY_WINDOW:
            cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
