import os

# MUST be set BEFORE importing cv2 so OpenCV's FFmpeg backend uses TCP
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"

from collections import Counter
import threading
import time
import cv2
import numpy as np
import requests
from ultralytics import YOLO

RTSP_URL = "rtsp://127.0.0.1:8554/vehicle"
API_URL = "http://127.0.0.1:8000/api/events"
CAMERA_ID = "cam_1"
LINE_Y_RATIO = 0.55  # Adjust between 0.35 and 0.75 to match road position

VEHICLE_CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}

TYPE_BOX_COLORS = {
    "car": (246, 130, 59),         # Blue (BGR)
    "motorcycle": (247, 85, 168),  # Purple (BGR)
    "bus": (129, 185, 16),         # Emerald (BGR)
    "truck": (22, 115, 249),       # Orange (BGR)
}


class RTSPReader:
    """Continuously drains the RTSP stream in a background thread to prevent frame corruption."""

    def __init__(self, url):
        self.cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.lock = threading.Lock()
        self.frame = None
        self.running = self.cap.isOpened()
        if self.running:
            threading.Thread(target=self._update, daemon=True).start()

    def _update(self):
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

    def release(self):
        self.running = False
        self.cap.release()


def estimate_color(crop):
    """Classify dominant body color from lower-middle hood/doors using fast NumPy masks."""
    if crop.size == 0:
        return "unknown"
    h, w, _ = crop.shape
    # Sample lower-middle vehicle body (45% to 82% height, 25% to 75% width)
    body = crop[int(h * 0.45):int(h * 0.82), int(w * 0.25):int(w * 0.75)]
    if body.size == 0:
        return "unknown"

    hsv = cv2.cvtColor(body, cv2.COLOR_BGR2HSV)
    h_ch = hsv[:, :, 0]
    s_ch = hsv[:, :, 1]
    v_ch = hsv[:, :, 2]

    low_sat = s_ch < 42
    chromatic = ~low_sat

    scores = {
        "black": int(np.sum((v_ch < 50) | (low_sat & (v_ch >= 50) & (v_ch <= 95)))),
        "silver/gray": int(np.sum(low_sat & (v_ch > 95) & (v_ch <= 175))),
        "white": int(np.sum(low_sat & (v_ch > 175))),
        "red": int(np.sum(chromatic & (v_ch >= 50) & ((h_ch <= 10) | (h_ch >= 168)))) * 2,
        "yellow/orange": int(np.sum(chromatic & (v_ch >= 50) & (h_ch >= 11) & (h_ch <= 25))) * 2,
        "green": int(np.sum(chromatic & (v_ch >= 50) & (h_ch >= 35) & (h_ch <= 85))) * 2,
        "blue": int(np.sum(chromatic & (v_ch >= 50) & (h_ch >= 86) & (h_ch <= 132))) * 2,
    }

    best_color, best_score = max(scores.items(), key=lambda x: x[1])
    return best_color if best_score > 0 else "unknown"


def send_event_async(payload):
    try:
        res = requests.post(API_URL, json=payload, timeout=2)
        if res.status_code != 200:
            print(f"[API Error] HTTP {res.status_code}: {res.text}")
    except Exception as e:
        print(f"[API Warning] Backend offline: {e}")


def main():
    model = YOLO("yolov8n.pt")
    reader = RTSPReader(RTSP_URL)

    if not reader.running:
        print("Error: Cannot connect to MediaMTX RTSP stream. Check MediaMTX & FFmpeg.")
        return

    print("Connected to RTSP stream over TCP. Press 'q' to quit.")
    prev_y = {}
    counted_ids = set()
    color_history = {}
    count_in, count_out = 0, 0

    while True:
        ret, frame = reader.read()
        if not ret:
            time.sleep(0.02)
            continue

        fh, fw = frame.shape[:2]
        line_y = int(fh * LINE_Y_RATIO)

        # Draw virtual counting boundary line
        cv2.line(frame, (0, line_y), (fw, line_y), (0, 215, 255), 3)
        cv2.putText(
            frame,
            "COUNTING BOUNDARY",
            (12, line_y - 10),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (0, 215, 255),
            2,
        )

        results = model.track(
            frame,
            classes=list(VEHICLE_CLASSES.keys()),
            conf=0.25,
            device="cpu",
            tracker="bytetrack.yaml",
            persist=True,
            verbose=False,
        )

        if results[0].boxes.id is not None:
            boxes = results[0].boxes.xyxy.cpu().numpy().astype(int)
            track_ids = results[0].boxes.id.cpu().numpy().astype(int)
            class_ids = results[0].boxes.cls.cpu().numpy().astype(int)

            for box, tid, cid in zip(boxes, track_ids, class_ids):
                x1, y1, x2, y2 = box
                cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
                v_type = VEHICLE_CLASSES.get(cid, "vehicle")

                # Multi-frame majority vote for stable color classification
                if len(color_history.get(tid, [])) < 5:
                    detected_c = estimate_color(frame[max(0, y1):y2, max(0, x1):x2])
                    if detected_c != "unknown":
                        color_history.setdefault(tid, []).append(detected_c)

                v_color = (
                    Counter(color_history[tid]).most_common(1)[0][0]
                    if color_history.get(tid)
                    else "unknown"
                )

                box_color = (16, 185, 129) if tid in counted_ids else TYPE_BOX_COLORS.get(v_type, (0, 255, 0))

                # Draw vehicle bounding box & center point
                cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, 2)
                cv2.circle(frame, (cx, cy), 4, (0, 0, 255), -1)

                # Draw dark badge with crisp white text (#ID TYPE | color)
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

                # Check boundary line crossing
                if tid in prev_y and tid not in counted_ids:
                    crossed_down = prev_y[tid] < line_y <= cy
                    crossed_up = prev_y[tid] > line_y >= cy
                    if crossed_down or crossed_up:
                        counted_ids.add(tid)
                        direction = "in" if crossed_down else "out"
                        if direction == "in":
                            count_in += 1
                        else:
                            count_out += 1

                        payload = {
                            "camera_id": CAMERA_ID,
                            "track_id": int(tid),
                            "vehicle_type": v_type,
                            "vehicle_color": v_color,
                            "event_type": "line_cross",
                            "direction": direction,
                        }
                        print(f"[CROSSED] {payload}")
                        threading.Thread(
                            target=send_event_async, args=(payload,), daemon=True
                        ).start()

                prev_y[tid] = cy

        # Top-left HUD overlay
        cv2.rectangle(frame, (10, 10), (285, 88), (15, 23, 42), -1)
        cv2.rectangle(frame, (10, 10), (285, 88), (56, 189, 248), 2)
        cv2.putText(frame, f"TOTAL CROSSED: {count_in + count_out}", (22, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (248, 250, 252), 2)
        cv2.putText(frame, f"IN: {count_in}   |   OUT: {count_out}", (22, 68), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (52, 211, 153), 2)

        cv2.imshow("Vehicle Analytics - Live Detection & Boundary", frame)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

    reader.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()