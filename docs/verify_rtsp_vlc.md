# Verifying RTSP Ingestion with VLC

Once MediaMTX and the FFmpeg feeder are running, verify both the raw camera feed and the annotated output feed in VLC before inspecting the dashboard.

## 1. Verify raw ingestion (`/vehicle`)

1. Start MediaMTX and the feeder:
   ```sh
   docker compose up -d mediamtx ffmpeg-feeder
   ```
   Or locally on Windows/Linux without Docker:
   ```sh
   ./scripts/feed_rtsp.sh
   ```
2. Open VLC Media Player -> **Media** -> **Open Network Stream** (`Ctrl+N`).
3. Enter:
   ```text
   rtsp://127.0.0.1:8554/vehicle
   ```
4. Click **Play**. If the stream stalls on UDP (common across Docker Desktop on Windows/WSL2), force RTSP over TCP in VLC:
   - **Tools** -> **Preferences** -> **Input / Codecs** -> check **Use RTP over RTSP (TCP)**, or pass it on the CLI:
     ```sh
     vlc --rtsp-tcp rtsp://127.0.0.1:8554/vehicle
     ```

## 2. Verify annotated output (`/annotated`)

Once DeepStream (or the CPU fallback with `PUSH_ANNOTATED_RTSP=true`) is running, open:

```text
rtsp://127.0.0.1:8554/annotated
```

You should see bounding boxes, tracker IDs, vehicle type/color labels, and the counting line overlaid on the video.

## 3. Quick CLI check without VLC

```sh
ffprobe -rtsp_transport tcp -v error -show_entries stream=codec_name,width,height,r_frame_rate -of default=noprint_wrappers=1 rtsp://127.0.0.1:8554/vehicle
```
