# VehicleAnalytics

Real-time vehicle detection, tracking, color classification, and line-crossing analytics built for NVIDIA DeepStream 7.1, MediaMTX, PostgreSQL, Flask, and React. Includes a CPU-only OpenCV + YOLOv8 + ByteTrack fallback pipeline for development hosts without an NVIDIA GPU.

---

## 1. Overview

The system ingests an RTSP video feed into MediaMTX, runs GPU-accelerated vehicle detection, NvDCF multi-object tracking, secondary body-color classification, and directional line-crossing analytics in DeepStream, persists deduplicated crossing events asynchronously to PostgreSQL, and streams live updates plus annotated video to a browser dashboard.

Key design guarantees:

- **Non-blocking video pipeline**: the DeepStream `pyds` pad probe pushes crossing events onto an in-memory `queue.Queue` (`maxsize=2048`). A background worker drains batches and retries with exponential backoff so GStreamer streaming threads never block on network or database I/O.
- **Double deduplication**: tracks are deduplicated both in memory (`BoundedTrackCache`) and in PostgreSQL (`UNIQUE (camera_id, track_id, event_type)`), so repeated crossings or retries never inflate counts.
- **One canonical vocabulary**: `white, black, silver, gray, red, blue, green, yellow, orange, brown, other` is shared across `deepstream/config/labels_color.txt`, the CPU fallback classifier, Flask schema validation, and the React UI color map.

---

## 2. Architecture

```mermaid
flowchart LR
    MP4["Camera / MP4<br/>(traffic.mp4)"] -->|FFmpeg RTSP TCP| MTX["MediaMTX<br/>:8554 /vehicle"]
    MTX -->|RTSP TCP| DS["DeepStream 7.1 Pipeline<br/>TrafficCamNet -> NvDCF -><br/>Secondary_CarColor -> nvdsanalytics"]
    MTX -.->|CPU profile fallback| CV["OpenCV + YOLOv8 + ByteTrack<br/>(cv_fallback --no-display)"]
    DS -->|nvdsosd -> nvv4l2h264enc -bf 0<br/>RTSP :8554 /annotated| MTX
    CV -.->|FFmpeg libx264 zerolatency -bf 0<br/>RTSP :8554 /annotated| MTX
    DS -->|queue.Queue + heartbeat + crop<br/>POST /api/events & /api/health/detector| API["Flask + Gunicorn<br/>(psycopg2 pool + /media)"]
    CV -.->|POST /api/events & /api/health/detector| API
    API -->|parameterized SQL| PG[("PostgreSQL 17")]
    API -->|SSE /api/stream/events<br/>+ REST /api/* + /media/*| UI["React Control Room<br/>(Overview / Live / History / Events / Settings)"]
    MTX -->|WebRTC WHEP :8889<br/>HLS :8888 fallback| UI
```

### Trade-offs & engineering notes

- **Why TrafficCamNet for primary detection**: NVIDIA's TAO TrafficCamNet (`960x544` DetectNet_v2 ResNet-18) is pre-tuned for traffic camera viewpoints and ships with an INT8 calibration table and TensorRT-friendly layers. Non-vehicle classes (`person`, `roadsign`) are suppressed in `config_infer_primary.txt` (`pre-cluster-threshold=1.1`) so `nvtracker` and the secondary classifier only spend GPU cycles on vehicles.
- **Why NvDCF over IOU tracking**: Pure IOU trackers drop IDs during brief occlusions or overlapping lanes. NvDCF (`tracker_NvDCF.yml`) pairs Kalman motion prediction with ColorNames and HOG appearance correlation filters (`enableReAssoc: 1`), preserving `object_id` stability across the counting line.
- **Why `Secondary_CarColor`**: Running a lightweight ResNet-18 attribute classifier (`operate-on-gie-id=1`, `operate-on-class-ids=0;1`) on cropped vehicle boxes avoids pixel-histogram heuristics under changing headlights/shadows on GPU, while `cv_fallback` uses HSV body-crop heuristics so CPU hosts still emit the same canonical color labels.
- **Why Gunicorn `workers=1` with `gthread`**: Server-Sent Events (`/api/stream/events`) broadcast via an in-process `EventBroker`. A single process with 8 threads ensures every connected dashboard client receives live events without adding Redis. Multi-worker scaling simply swaps `EventBroker` for Redis Pub/Sub.

---

## 3. Prerequisites

| Component | GPU Production Target | CPU Local / Fallback |
|---|---|---|
| OS | Ubuntu 22.04 / 24.04 LTS | Linux, macOS, or Windows 10/11 |
| NVIDIA Driver & CUDA | Driver >= 535.183, CUDA 12.6 (bundled in DS 7.1 image) | Not required |
| DeepStream SDK | `nvcr.io/nvidia/deepstream:7.1-triton-multiarch` + `pyds` 1.2.0 | Not required |
| Container Runtime | Docker Engine + Docker Compose v2 + `nvidia-container-toolkit` | Docker Engine + Compose v2 |
| Database | PostgreSQL 17 (via Compose or host) | PostgreSQL 17 |
| Node.js (for local UI dev) | Node.js >= 20 LTS | Node.js >= 20 LTS |
| Python (for tests/scripts) | Python 3.11 | Python 3.11 |
| Media Tools | FFmpeg, VLC (optional for RTSP verification) | FFmpeg, VLC |

### Sample video & large binaries

Large files (`*.mp4`, `*.pt`, `*.engine`, `mediamtx.exe`) are excluded from Git via `.gitignore`.

- Place any H.264 MP4 traffic clip at `./traffic.mp4` (or point `VIDEO_SOURCE` in `.env` to your clip). You can use NVIDIA's sample stream from the DeepStream container (`/opt/nvidia/deepstream/deepstream/samples/streams/sample_720p.mp4`) or a traffic clip from Pexels/Pixabay.
- For CPU fallback, Ultralytics automatically downloads `yolov8n.pt` on first run if missing in the repo root.
- For DeepStream, run `./deepstream/download_models.sh` inside the DeepStream container (the container entrypoint runs it automatically) to fetch TrafficCamNet from NGC and copy `Secondary_CarColor` from `/opt/nvidia/deepstream/deepstream/samples/models/Secondary_CarColor/`.

---

## 4. Quick Start (GPU / DeepStream)

1. **Create `.env` from the template** and set a strong `DB_PASSWORD`:
   ```sh
   cp .env.example .env
   ```
2. **Verify NVIDIA Container Toolkit** works on the host:
   ```sh
   docker run --rm --gpus all nvidia/cuda:12.6.0-base-ubuntu22.04 nvidia-smi
   ```
3. **Start the full stack** (Postgres + MediaMTX + FFmpeg feeder + Backend + Frontend + DeepStream):
   ```sh
   make up
   ```
   *(First DeepStream startup compiles TensorRT `.engine` caches for your GPU into `deepstream/models/`, which takes 2-4 minutes; subsequent restarts load the cached engines in seconds.)*
4. **Open the dashboard**:
   - Control Room UI: `http://localhost:3000`
   - Raw RTSP verification in VLC: see [docs/verify_rtsp_vlc.md](docs/verify_rtsp_vlc.md)

---

## 5. Quick Start (CPU Fallback)

For laptops or CI hosts without an NVIDIA GPU:

### Option A: Docker Compose (`cpu` profile)

```sh
cp .env.example .env
make up-cpu
```

This starts Postgres, MediaMTX, FFmpeg feeder, Backend, Frontend, and `cv-fallback` (with `deepstream` scaled to `0`), publishing annotated frames to `rtsp://mediamtx:8554/annotated`.

### Option B: Local processes (without containerizing Python/React)

1. Start Postgres & MediaMTX:
   ```sh
   docker compose up -d postgres mediamtx
   python database/migrate.py
   ```
2. Stream the sample MP4 into MediaMTX:
   ```sh
   make feed
   # or directly: ./scripts/start_feed.sh (Windows: .\scripts\start_feed.ps1)
   ```
3. Run the backend API:
   ```sh
   cd backend && gunicorn -c gunicorn.conf.py wsgi:app
   ```
4. Run the CPU detector:
   ```sh
   python cv_fallback/detect_vehicles.py --no-display
   ```
5. Run the React dev server:
   ```sh
   npm --prefix frontend install && npm --prefix frontend run dev
   ```

---

## 6. Configuration Reference

### Environment Variables (`.env.example`)

| Variable | Default | Purpose |
|---|---|---|
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | `127.0.0.1`, `5432`, `vehicle_analytics`, `vehicle_admin` | PostgreSQL connection settings |
| `DB_POOL_MIN`, `DB_POOL_MAX` | `2`, `10` | `psycopg2` `ThreadedConnectionPool` bounds |
| `BACKEND_HOST`, `BACKEND_PORT` | `0.0.0.0`, `8000` | Gunicorn bind host and port |
| `CORS_ORIGINS` | `http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173` | Comma-separated allowed CORS origins |
| `LOG_LEVEL` | `INFO` | Structured logging threshold |
| `RTSP_URL`, `ANNOTATED_RTSP_URL` | `rtsp://127.0.0.1:8554/vehicle`, `.../annotated` | Input camera stream and annotated output target |
| `MEDIAMTX_API_URL`, `MEDIAMTX_PUBLIC_HOST` | `http://127.0.0.1:9997`, `localhost` | MediaMTX control API & browser-facing hostname |
| `WEBRTC_PORT`, `HLS_PORT`, `RTSP_PORT` | `8889`, `8888`, `8554` | MediaMTX playback/ingest ports |
| `CAMERA_ID`, `LINE_Y_RATIO`, `CONFIDENCE_THRESHOLD` | `cam_1`, `0.55`, `0.25` | Camera tag, boundary ratio, detector threshold |
| `PUSH_ANNOTATED_RTSP`, `DISPLAY_WINDOW` | `true`, `false` | Enable RTSP re-publish or local OpenCV window |
| `BACKEND_HEALTH_URL`, `MEDIA_DIR`, `COUNTING_LINE_CONFIG` | `/api/health/detector`, `media`, `config/counting_line.json` | Detector heartbeat target, snapshot directory, line config JSON |
| `YOLO_IMGSZ`, `ANNOTATED_FPS` | `416`, `15` | CPU fallback inference size & output stream framerate |
| `VITE_API_URL`, `VITE_MEDIAMTX_WEBRTC_URL`, `VITE_MEDIAMTX_HLS_URL`, `VITE_STREAM_PATH` | `http://127.0.0.1:8000`, `:8889`, `:8888`, `annotated` | Frontend API and stream endpoints |

### DeepStream Config Files (`deepstream/config/`)

- **`config_infer_primary.txt`**:
  - `tlt-encoded-model` / `tlt-model-key`: loads encrypted TAO TrafficCamNet `.etlt` with key `tlt_encode` and caches the compiled TensorRT plan in `model-engine-file`.
  - `network-mode=2`: builds FP16 TensorRT engine (portable across Turing/Ampere/Ada/Hopper without INT8 calibration drift).
  - `infer-dims=3;544;960`, `output-blob-names=output_cov/Sigmoid;output_bbox/BiasAdd`: matches DetectNet_v2 input/output tensors.
  - `[class-attrs-2]` & `[class-attrs-3]` (`pre-cluster-threshold=1.1`): suppresses `person` and `roadsign` detections so only `car` (`0`) and `bicycle` (`1`) proceed.
- **`tracker_NvDCF.yml`**:
  - `VisualTracker.visualTrackerType: 1` with `useColorNames: 1` and `useHog: 1`: enables NvDCF appearance tracking.
  - `TargetManagement.maxShadowTrackingAge: 30` & `TrajectoryManagement.enableReAssoc: 1`: maintains track IDs across brief occlusions.
- **`config_infer_secondary_color.txt`**:
  - `is-classifier=1`, `gie-unique-id=2`, `operate-on-gie-id=1`, `operate-on-class-ids=0;1`: runs Secondary_CarColor only on vehicles from PGIE 1.
  - `input-object-min-width=40`, `input-object-min-height=40`, `classifier-threshold=0.45`: skips tiny distant crops where color is noisy.
  - `labelfile-path=/app/deepstream/config/labels_color.txt`: maps the 12 Softmax classes directly into the canonical color vocabulary.
- **`config_nvdsanalytics.txt`**:
  - `config-width=1280`, `config-height=720`: matches `nvstreammux` frame size.
  - `line-crossing-in=640;320;640;470;0;396;1280;396` & `line-crossing-out=640;470;640;320;0;396;1280;396`: 8-value format `(dir_x1;dir_y1;dir_x2;dir_y2;line_x1;line_y1;line_x2;line_y2)` placing a horizontal boundary at `y=396` (55% height) with opposing inbound/outbound direction vectors.

---

## 7. API Reference

All errors return a consistent JSON envelope:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Invalid event payload",
    "details": { "color": "Unsupported color 'silver/gray'; expected ..." }
  }
}
```

| Method & Path | Description |
|---|---|
| `GET /api/health` | Verifies PostgreSQL pool connectivity and latency (`200` ok, `503` unavailable). |
| `GET /api/health/system` | Aggregates backend uptime, DB latency, MediaMTX `/vehicle` & `/annotated` path status, detector heartbeat/FPS, and last event age. |
| `POST /api/health/detector` | Receives 5-second detector heartbeats (`camera_id`, `pipeline_mode`, `fps`, `queue_depth`). |
| `POST /api/events` | Validates and persists a crossing event idempotently (`201` created, `200` duplicate, `400` validation error), saves optional `snapshot_b64` JPEG crop, and broadcasts over SSE. |
| `GET /api/events` | Paginated ledger supporting `search` (track ID), `sort_by`, `sort_dir`, `limit`, `offset`, `color`, `type`, `direction`, `camera_id`, `from`, `to`. |
| `GET /api/events/export` | Downloads filtered crossing events as a CSV attachment (`vehicle_events.csv`). |
| `GET /media/<path>` | Serves cropped vehicle snapshot JPEGs stored on disk. |
| `GET /api/analytics/summary` | Returns `total_vehicles`, `by_type`, `by_color`, `by_direction`, `speed_stats`, and `recent_events` (supports `from`, `to`, `camera_id`). |
| `GET /api/analytics/timeseries` | Returns time-bucketed counts (`in_count`, `out_count`, `count`) for `bucket=minute\|hour\|day` with optional `from`/`to`/`camera_id`. |
| `GET /api/analytics/insights` | Returns busiest hour, average vehicles/min, current 5-min rate vs last-hour average, speed estimate stats, and 24x7 weekday×hour heatmap. |
| `GET / POST /api/cameras` | Lists registered cameras with event totals or creates/updates a camera record. |
| `GET / PUT /api/cameras/<id>/config` | Reads or updates per-camera counting line coordinates, direction names, anchor (`bottom_center`/`centroid`), min track age, and two-line speed calibration. |
| `GET /api/alerts` | Evaluates enabled alert rules (`high_flow_rate`, `feed_stalled`, `detector_offline`) against live metrics. |
| `POST / PATCH / DELETE /api/alerts/rules` | Creates, toggles, updates, or deletes configurable alert rules. |
| `POST /api/demo/seed` | Seeds synthetic 24-hour demo traffic history for presentations when the GPU node is offline. |
| `GET /api/stream-info` | Returns MediaMTX WebRTC WHEP, HLS, RTSP URLs and live readiness for the selected camera. |
| `GET /api/stream/events` | Server-Sent Events stream with `Last-Event-ID` replay, `retry: 3000`, `event: vehicle` frames, and 15s keepalives. |

### Feature Summary & Keyboard Shortcuts

- **Crossing Snapshots**: Detectors attach a max-240px JPEG crop (`snapshot_b64`) on crossing; thumbnails appear in the events table with a click-to-enlarge modal served from `/media/`.
- **Upgraded Ledger**: Track ID search, multi-facet filters, date range, sortable columns, CSV export, and pause-live toggle.
- **Peak-Hour & 24x7 Heatmap**: History view displays busiest hour, flow rate deltas, and a local-time weekday×hour heatmap.
- **Speed Estimate (Flagged)**: Optional two-line calibration in `config/counting_line.json` or Settings computes an estimated `km/h` per crossing.
- **Alerts & System Health**: Configurable rule thresholds surfaced as banners and toasts; live DB latency, MediaMTX path status, and 5s detector heartbeats in Health/Settings.
- **Multi-Camera & Report Export**: Top-bar camera selector filters every query/chart; `REPORT` downloads a self-contained printable HTML/PDF summary; `DEMO SEED` / `make seed-demo` populates 24h synthetic history.
- **Keyboard Shortcuts**: `T` theme, `K` TV/kiosk auto-rotate mode, `R` refresh, `F` fullscreen video, `/` focus Track ID search, `1-5` switch views, `?` help overlay.

---

## 8. Database Schema & Migrations

Migrations live in `database/migrations/` and run automatically on fresh Postgres container init (`/docker-entrypoint-initdb.d`) or manually via `python database/migrate.py`:

- `001_init.sql`: creates `schema_migrations`, `vehicles`, `vehicle_events` (with `TIMESTAMPTZ` UTC timestamps, `confidence` check constraint, and `CONSTRAINT uq_event_once UNIQUE (camera_id, track_id, event_type)`), and `vehicle_counts`.
- `002_analytics_indexes.sql`: creates B-tree indexes on `event_time DESC`, `color`, `vehicle_type`, `direction`, `(camera_id, event_time DESC)`, and `count_date`.
- `003_features_and_cameras.sql`: creates `cameras`, `alert_rules`, and `detector_heartbeats` tables, seeds `cam_1` and default alert rules, and adds `snapshot_path` and `speed_kmh` columns to `vehicle_events`.

---

## 9. Testing

Run all backend, DeepStream helper, and CPU fallback unit tests plus frontend lint and build:

```sh
make test
```

Or individually:

```sh
python -m pytest backend/tests deepstream/tests cv_fallback/tests -v
npm --prefix frontend run lint
npm --prefix frontend run build
```

---

## 10. Production Deployment & Security Hygiene

### Single GPU VM + TLS

1. Provision an Ubuntu 22.04+ GPU VM with Docker + NVIDIA Container Toolkit.
2. Clone the repo, create `.env` with strong credentials, and place your camera/MP4 source.
3. Run Caddy in front of the Compose stack using `deploy/Caddyfile` (update `analytics.example.com` and update `VITE_MEDIAMTX_WEBRTC_URL` / `VITE_MEDIAMTX_HLS_URL` to `https://<your-domain>/webrtc` and `https://<your-domain>/hls`).

### Removing previously committed secrets from Git history

If `.env`, `auto.key`, or `auto.crt` were ever committed to an upstream repo prior to `.gitignore`, scrub them from history with `git filter-repo` before pushing:

```sh
git filter-repo --invert-paths --path .env --path auto.key --path auto.crt
git push --force --all
```

Rotate any database password exposed in an earlier `.env`.

---

## 11. Screenshots

Generated with `make screenshots` (`scripts/capture_screenshots.py`):

- [docs/screenshots/overview-1920x1080.png](docs/screenshots/overview-1920x1080.png) — Full-viewport desktop Control Room (no page scroll at 1080p)
- [docs/screenshots/overview-1366x768.png](docs/screenshots/overview-1366x768.png) — Laptop 1366x768 responsive view
- [docs/screenshots/mobile-390x844.png](docs/screenshots/mobile-390x844.png) — Mobile 390x844 responsive view

---

## 12. Troubleshooting ("Feed Offline" & Common Issues)

- **Annotated Live Feed shows `FEED OFFLINE` / `NO SIGNAL`**:
  1. Check MediaMTX paths at `http://localhost:9997/v3/paths/list` or in the dashboard's **System Health** panel. Both `vehicle` (raw input) and `annotated` (detector output) must report `ready: true`.
  2. If `vehicle` is offline, start the feeder (`make feed`, `.\scripts\start_feed.ps1`, or `docker compose up -d ffmpeg-feeder`).
  3. If `vehicle` is ready but `annotated` is offline, ensure either `deepstream` or `cv_fallback` is running with `ANNOTATED_RTSP_URL=rtsp://127.0.0.1:8554/annotated` (or `rtsp://mediamtx:8554/annotated` in Docker) and `--no-display` when headless.
  4. For WebRTC behind Docker NAT or corporate firewalls, ensure `8189/udp` and `8189/tcp` are exposed, `webrtcAdditionalHosts` in `mediamtx.yml` includes `localhost` (and your host LAN IP for remote viewers), or let the player fall back to Low-Latency HLS automatically.
- **Ticker shows older timestamps than header SYNC**: Header `SYNC` displays when the UI last fetched from the API, while event rows show when the vehicle actually crossed the line (stored in UTC, rendered in your browser's local timezone with a `UTC:` tooltip). If event timestamps lag, verify the detector is running and online in System Health.
- **DeepStream exits on startup with missing `.engine` or `.caffemodel`**: Verify `./deepstream/download_models.sh` ran inside the DeepStream container and `deepstream/models/` is writable.
- **VLC shows black screen or stalls on RTSP**: Force RTSP over TCP (`vlc --rtsp-tcp rtsp://127.0.0.1:8554/annotated`).

---

## 13. Limitations & Future Work

- Multi-camera support currently shares one `config_nvdsanalytics.txt` geometry; per-camera line definitions can be added via `line-crossing-stream-<n>` sections keyed by `nvstreammux` pad index.
- In-process SSE `EventBroker` assumes `workers=1` in Gunicorn; horizontal scaling across multiple backend replicas requires swapping `EventBroker` for Redis Pub/Sub.
- `Secondary_CarColor` operates on daytime/well-lit RGB crops; severe night glare reduces confidence and falls back toward `other`.
