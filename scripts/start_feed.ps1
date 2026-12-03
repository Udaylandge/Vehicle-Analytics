param(
    [string]$VideoSource = $(if ($env:VIDEO_SOURCE) { $env:VIDEO_SOURCE } else { "traffic.mp4" }),
    [string]$RtspUrl = $(if ($env:RTSP_URL) { $env:RTSP_URL } else { "rtsp://127.0.0.1:8554/vehicle" })
)

if (-not (Test-Path $VideoSource)) {
    Write-Error "Video file '$VideoSource' not found. Set -VideoSource or VIDEO_SOURCE."
    exit 1
}

Write-Host "Streaming '$VideoSource' -> '$RtspUrl' (looping, RTSP over TCP)..."
& ffmpeg -re -stream_loop -1 -i $VideoSource `
  -c:v libx264 -preset veryfast -tune zerolatency -pix_fmt yuv420p -g 30 -bf 0 -an `
  -f rtsp -rtsp_transport tcp $RtspUrl
