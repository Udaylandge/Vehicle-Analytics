#!/usr/bin/env sh
# Loop an MP4 file continuously into MediaMTX over RTSP/TCP for local or Docker runs.
set -eu

VIDEO_SOURCE="${VIDEO_SOURCE:-traffic.mp4}"
RTSP_URL="${RTSP_URL:-rtsp://127.0.0.1:8554/vehicle}"

if [ ! -f "$VIDEO_SOURCE" ]; then
  echo "Error: video file '$VIDEO_SOURCE' not found." >&2
  echo "Provide a sample H.264 MP4 or set VIDEO_SOURCE=/path/to/video.mp4" >&2
  exit 1
fi

echo "Streaming '$VIDEO_SOURCE' -> '$RTSP_URL' (looping, RTSP over TCP)..."
exec ffmpeg -re -stream_loop -1 -i "$VIDEO_SOURCE" \
  -c:v libx264 -preset veryfast -tune zerolatency -pix_fmt yuv420p -g 30 -bf 0 -an \
  -f rtsp -rtsp_transport tcp "$RTSP_URL"
