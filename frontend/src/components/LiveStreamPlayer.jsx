import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Hls from "hls.js";

const ENV_WEBRTC = (import.meta.env.VITE_MEDIAMTX_WEBRTC_URL || "http://localhost:8889").replace(/\/+$/, "");
const ENV_HLS = (import.meta.env.VITE_MEDIAMTX_HLS_URL || "http://localhost:8888").replace(/\/+$/, "");
const ENV_PATH = (import.meta.env.VITE_STREAM_PATH || "annotated").replace(/^\/+|\/+$/g, "");

export default function LiveStreamPlayer({ streamInfo, compact = false }) {
  const stageRef = useRef(null);
  const videoRef = useRef(null);
  const [mode, setMode] = useState("whep"); // whep | hls
  const [state, setState] = useState("connecting"); // connecting | live | offline | error
  const [reason, setReason] = useState("Negotiating MediaMTX stream...");
  const [fps, setFps] = useState(0);
  const [resolution, setResolution] = useState({ w: 0, h: 0 });
  const [muted, setMuted] = useState(false);
  const [retryTick, setRetryTick] = useState(0);
  const [retryDelayMs, setRetryDelayMs] = useState(1000);
  const attemptRef = useRef(0);

  const whepUrl = useMemo(
    () => streamInfo?.webrtc_whep_url || `${ENV_WEBRTC}/${ENV_PATH}/whep`,
    [streamInfo]
  );
  const hlsUrl = useMemo(
    () => streamInfo?.hls_url || `${ENV_HLS}/${ENV_PATH}/index.m3u8`,
    [streamInfo]
  );

  const tryAutoplay = useCallback(async (video) => {
    if (!video) return;
    try {
      video.muted = false;
      setMuted(false);
      await video.play();
    } catch {
      try {
        video.muted = true;
        setMuted(true);
        await video.play();
      } catch {
        // Ignore if element is detached
      }
    }
  }, []);

  const toggleFullscreen = useCallback(async () => {
    const el = stageRef.current;
    if (!el) return;
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
      } else if (typeof el.requestFullscreen === "function") {
        await el.requestFullscreen();
      }
    } catch {
      // Ignore fullscreen denial
    }
  }, []);

  const togglePiP = useCallback(async () => {
    const video = videoRef.current;
    if (!video) return;
    try {
      if (document.pictureInPictureElement) {
        await document.exitPictureInPicture();
      } else if (document.pictureInPictureEnabled && typeof video.requestPictureInPicture === "function") {
        await video.requestPictureInPicture();
      }
    } catch {
      // Ignore PiP unsupported/error
    }
  }, []);

  const toggleMute = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    video.muted = !video.muted;
    setMuted(video.muted);
  }, []);

  // Keyboard shortcut 'F' event listener
  useEffect(() => {
    const handler = () => {
      toggleFullscreen();
    };
    window.addEventListener("va:toggle-fullscreen", handler);
    return () => window.removeEventListener("va:toggle-fullscreen", handler);
  }, [toggleFullscreen]);

  // Measure rendered video frame rate and track resolution from video element stats.
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return undefined;

    const updateDims = () => {
      if (video.videoWidth && video.videoHeight) {
        setResolution({ w: video.videoWidth, h: video.videoHeight });
      }
    };
    video.addEventListener("loadedmetadata", updateDims);
    video.addEventListener("resize", updateDims);

    if (typeof video.requestVideoFrameCallback !== "function") {
      return () => {
        video.removeEventListener("loadedmetadata", updateDims);
        video.removeEventListener("resize", updateDims);
      };
    }

    let frames = 0;
    let windowStart = performance.now();
    let handle = 0;
    let active = true;

    const onFrame = (now) => {
      if (!active) return;
      frames += 1;
      const elapsed = now - windowStart;
      if (elapsed >= 1000) {
        setFps(Math.round((frames * 1000) / elapsed));
        frames = 0;
        windowStart = now;
      }
      updateDims();
      handle = video.requestVideoFrameCallback(onFrame);
    };

    handle = video.requestVideoFrameCallback(onFrame);
    return () => {
      active = false;
      video.removeEventListener("loadedmetadata", updateDims);
      video.removeEventListener("resize", updateDims);
      if (typeof video.cancelVideoFrameCallback === "function") {
        video.cancelVideoFrameCallback(handle);
      }
    };
  }, [mode, retryTick]);

  // Primary WHEP negotiation -> automatic HLS fallback -> exponential backoff retry.
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return undefined;

    let cancelled = false;
    let pc = null;
    let hls = null;
    let retryTimer = null;
    let whepTimer = null;
    let trackReceived = false;
    const abort = new AbortController();

    setState("connecting");
    setFps(0);
    setReason(mode === "whep" ? "Connecting WebRTC (WHEP)..." : "Connecting Low-Latency HLS...");

    const scheduleReconnect = (errMsg, nextState = "offline") => {
      if (cancelled) return;
      setState(nextState);
      setReason(errMsg);
      const delay = Math.min(15000, 1000 * Math.pow(2, Math.min(attemptRef.current, 4)));
      attemptRef.current += 1;
      setRetryDelayMs(delay);
      retryTimer = setTimeout(() => {
        if (!cancelled) {
          setMode("whep");
          setRetryTick((n) => n + 1);
        }
      }, delay);
    };

    async function startWhep() {
      try {
        if (typeof RTCPeerConnection === "undefined") {
          throw new Error("WebRTC unavailable in this browser");
        }
        pc = new RTCPeerConnection({ iceServers: [] });
        pc.addTransceiver("video", { direction: "recvonly" });
        pc.addTransceiver("audio", { direction: "recvonly" });

        pc.ontrack = (event) => {
          if (!cancelled && videoRef.current && event.streams[0]) {
            trackReceived = true;
            if (whepTimer) {
              clearTimeout(whepTimer);
              whepTimer = null;
            }
            videoRef.current.srcObject = event.streams[0];
            tryAutoplay(videoRef.current);
            attemptRef.current = 0;
            setState("live");
            setReason("");
          }
        };

        whepTimer = setTimeout(() => {
          if (!cancelled && !trackReceived) {
            setReason("WebRTC ICE timeout -> switching to HLS");
            setMode("hls");
          }
        }, 3000);

        pc.onconnectionstatechange = () => {
          if (cancelled || !pc) return;
          if (pc.connectionState === "failed" || pc.connectionState === "disconnected") {
            setReason(`WebRTC ${pc.connectionState}; falling back to HLS`);
            setMode("hls");
          }
        };

        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);

        const res = await fetch(whepUrl, {
          method: "POST",
          headers: { "Content-Type": "application/sdp" },
          body: offer.sdp,
          signal: abort.signal,
        });

        if (!res.ok) {
          throw new Error(`WHEP HTTP ${res.status} (no active publisher)`);
        }

        const answerSdp = await res.text();
        if (cancelled) return;
        await pc.setRemoteDescription({ type: "answer", sdp: answerSdp });
      } catch (err) {
        if (!cancelled) {
          setReason(`${err?.message || "WHEP failed"} -> falling back to HLS`);
          setMode("hls");
        }
      }
    }

    function startHls() {
      video.srcObject = null;
      if (Hls.isSupported()) {
        hls = new Hls({ lowLatencyMode: true, backBufferLength: 10 });
        hls.loadSource(hlsUrl);
        hls.attachMedia(video);
        hls.on(Hls.Events.MANIFEST_PARSED, () => {
          if (!cancelled) {
            tryAutoplay(video);
            attemptRef.current = 0;
            setState("live");
            setReason("");
          }
        });
        hls.on(Hls.Events.ERROR, (_ev, data) => {
          if (!cancelled && data.fatal) {
            const detail = data.response?.code
              ? `HLS HTTP ${data.response.code}`
              : data.details || "HLS stream unavailable";
            scheduleReconnect(`Annotated feed offline (${detail})`, data.response?.code >= 500 ? "error" : "offline");
          }
        });
      } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
        video.src = hlsUrl;
        video.onloadeddata = () => {
          if (!cancelled) {
            attemptRef.current = 0;
            setState("live");
            setReason("");
          }
        };
        video.onerror = () => {
          if (!cancelled) {
            scheduleReconnect("Native HLS stream unavailable");
          }
        };
      } else {
        scheduleReconnect("Neither WebRTC nor HLS is supported in this browser", "error");
      }
    }

    if (mode === "whep") {
      startWhep();
    } else {
      startHls();
    }

    return () => {
      cancelled = true;
      abort.abort();
      if (retryTimer) clearTimeout(retryTimer);
      if (whepTimer) clearTimeout(whepTimer);
      if (pc) pc.close();
      if (hls) hls.destroy();
    };
  }, [mode, whepUrl, hlsUrl, retryTick, tryAutoplay]);

  const isLive = state === "live";
  const pipSupported = typeof document !== "undefined" && Boolean(document.pictureInPictureEnabled);

  return (
    <article className={`panel video-panel ${compact ? "video-panel-compact" : ""}`}>
      <div className="panel-head">
        <div className="video-title-row">
          <span className={`rec-tag ${isLive ? "is-live" : state === "connecting" ? "is-tuning" : "is-offline"}`}>
            <span className="rec-dot" aria-hidden="true" />
            {isLive ? "LIVE" : state === "connecting" ? "CONNECTING" : state === "error" ? "ERROR" : "OFFLINE"}
          </span>
          <h2>Annotated Feed</h2>
          {streamInfo?.camera_id && <span className="count-tag mono">{streamInfo.camera_id}</span>}
        </div>

        <div className="video-meta-controls">
          <span className="fps-readout mono" aria-label="Stream stats">
            {isLive && fps > 0 ? `${fps} FPS` : "-- FPS"}
            {resolution.w > 0 ? ` · ${resolution.w}x${resolution.h}` : ""}
            {` · ${mode.toUpperCase()}`}
          </span>
          <div className="segmented-ctrl" role="group" aria-label="Stream protocol">
            <button
              type="button"
              className={mode === "whep" ? "active" : ""}
              onClick={() => {
                attemptRef.current = 0;
                setMode("whep");
              }}
            >
              WHEP
            </button>
            <button
              type="button"
              className={mode === "hls" ? "active" : ""}
              onClick={() => {
                attemptRef.current = 0;
                setMode("hls");
              }}
            >
              HLS
            </button>
          </div>
          <button type="button" className="mini-btn" onClick={toggleMute} title={muted ? "Unmute" : "Mute"}>
            {muted ? "UNMUTE" : "AUDIO"}
          </button>
          {pipSupported && (
            <button type="button" className="mini-btn" onClick={togglePiP} title="Picture-in-Picture">
              PIP
            </button>
          )}
          <button type="button" className="mini-btn" onClick={toggleFullscreen} title="Fullscreen (F)">
            FULL
          </button>
          <button
            type="button"
            className="mini-btn"
            onClick={() => {
              attemptRef.current = 0;
              setMode("whep");
              setRetryTick((n) => n + 1);
            }}
          >
            RECONNECT
          </button>
        </div>
      </div>

      <div className="video-stage" ref={stageRef}>
        <video
          ref={videoRef}
          autoPlay
          playsInline
          muted={muted}
          className={isLive ? "video-visible" : "video-hidden"}
        />

        {isLive && (
          <div className="video-overlay-chips mono" aria-hidden="true">
            <span className="overlay-chip">{mode.toUpperCase()}</span>
            {fps > 0 && <span className="overlay-chip">{fps} FPS</span>}
            {resolution.w > 0 && (
              <span className="overlay-chip">
                {resolution.w}x{resolution.h}
              </span>
            )}
          </div>
        )}

        {!isLive && (
          <div className="video-offline-slate" role="status">
            <div className="slate-badge">
              {state === "connecting" ? "TUNING STREAM" : state === "error" ? "STREAM ERROR" : "FEED OFFLINE"}
            </div>
            <p className="slate-title">
              {reason || "Annotated stream is currently offline"}
            </p>
            <p className="slate-detail mono">
              Publisher expected on <code>{whepUrl}</code> or <code>{hlsUrl}</code>
            </p>
            {(state === "offline" || state === "error") && (
              <p className="slate-detail mono">
                Auto-retry in {Math.round(retryDelayMs / 1000)}s (exponential backoff)
              </p>
            )}
            <button
              type="button"
              className="ctrl-btn"
              onClick={() => {
                attemptRef.current = 0;
                setMode("whep");
                setRetryTick((n) => n + 1);
              }}
            >
              RETRY NOW
            </button>
          </div>
        )}
      </div>
    </article>
  );
}
