import { useEffect, useMemo, useRef, useState } from "react";
import Hls from "hls.js";

const ENV_WEBRTC = (import.meta.env.VITE_MEDIAMTX_WEBRTC_URL || "http://localhost:8889").replace(/\/+$/, "");
const ENV_HLS = (import.meta.env.VITE_MEDIAMTX_HLS_URL || "http://localhost:8888").replace(/\/+$/, "");
const ENV_PATH = (import.meta.env.VITE_STREAM_PATH || "annotated").replace(/^\/+|\/+$/g, "");

export default function LiveStreamPlayer({ streamInfo }) {
  const videoRef = useRef(null);
  const [mode, setMode] = useState("whep"); // whep | hls
  const [state, setState] = useState("connecting"); // connecting | live | offline
  const [fps, setFps] = useState(0);
  const [retryTick, setRetryTick] = useState(0);

  const whepUrl = useMemo(
    () => streamInfo?.webrtc_whep_url || `${ENV_WEBRTC}/${ENV_PATH}/whep`,
    [streamInfo]
  );
  const hlsUrl = useMemo(
    () => streamInfo?.hls_url || `${ENV_HLS}/${ENV_PATH}/index.m3u8`,
    [streamInfo]
  );

  // Measure rendered video frame rate when browser supports requestVideoFrameCallback.
  useEffect(() => {
    const video = videoRef.current;
    if (!video || typeof video.requestVideoFrameCallback !== "function") return undefined;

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
      handle = video.requestVideoFrameCallback(onFrame);
    };

    handle = video.requestVideoFrameCallback(onFrame);
    return () => {
      active = false;
      if (typeof video.cancelVideoFrameCallback === "function") {
        video.cancelVideoFrameCallback(handle);
      }
    };
  }, [mode, retryTick]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return undefined;

    let cancelled = false;
    let pc = null;
    let hls = null;
    const abort = new AbortController();

    setState("connecting");
    setFps(0);

    async function startWhep() {
      try {
        pc = new RTCPeerConnection({ iceServers: [] });
        pc.addTransceiver("video", { direction: "recvonly" });
        pc.addTransceiver("audio", { direction: "recvonly" });

        pc.ontrack = (event) => {
          if (!cancelled && videoRef.current && event.streams[0]) {
            videoRef.current.srcObject = event.streams[0];
            videoRef.current.play().catch(() => {});
            setState("live");
          }
        };

        pc.onconnectionstatechange = () => {
          if (cancelled || !pc) return;
          if (pc.connectionState === "failed" || pc.connectionState === "disconnected") {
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
          throw new Error(`WHEP HTTP ${res.status}`);
        }

        const answerSdp = await res.text();
        if (cancelled) return;
        await pc.setRemoteDescription({ type: "answer", sdp: answerSdp });
      } catch {
        if (!cancelled) {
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
            video.play().catch(() => {});
            setState("live");
          }
        });
        hls.on(Hls.Events.ERROR, (_ev, data) => {
          if (!cancelled && data.fatal) {
            setState("offline");
          }
        });
      } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
        video.src = hlsUrl;
        video.onloadeddata = () => !cancelled && setState("live");
        video.onerror = () => !cancelled && setState("offline");
      } else {
        setState("offline");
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
      if (pc) pc.close();
      if (hls) hls.destroy();
    };
  }, [mode, whepUrl, hlsUrl, retryTick]);

  const isLive = state === "live";

  return (
    <article className="panel video-panel">
      <div className="panel-head">
        <div className="video-title-row">
          <span className={`rec-tag ${isLive ? "is-live" : "is-offline"}`}>
            <span className="rec-dot" aria-hidden="true" />
            {isLive ? "REC / LIVE" : state === "connecting" ? "TUNING" : "NO SIGNAL"}
          </span>
          <h2>Annotated Feed</h2>
        </div>

        <div className="video-meta-controls">
          <span className="fps-readout mono" aria-label="Rendered stream frame rate">
            {isLive && fps > 0 ? `${fps} FPS` : "-- FPS"} · {mode.toUpperCase()}
          </span>
          <div className="segmented-ctrl" role="group" aria-label="Stream protocol">
            <button
              type="button"
              className={mode === "whep" ? "active" : ""}
              onClick={() => setMode("whep")}
            >
              WHEP
            </button>
            <button
              type="button"
              className={mode === "hls" ? "active" : ""}
              onClick={() => setMode("hls")}
            >
              HLS
            </button>
          </div>
          <button
            type="button"
            className="mini-btn"
            onClick={() => {
              setMode("whep");
              setRetryTick((n) => n + 1);
            }}
          >
            RECONNECT
          </button>
        </div>
      </div>

      <div className="video-stage">
        <video
          ref={videoRef}
          autoPlay
          muted
          playsInline
          controls={isLive}
          className={isLive ? "video-visible" : "video-hidden"}
        />

        {!isLive && (
          <div className="video-offline-slate" role="status">
            <div className="slate-badge">FEED OFFLINE</div>
            <p className="slate-title">
              {state === "connecting"
                ? "Negotiating MediaMTX stream..."
                : "Annotated stream is currently offline"}
            </p>
            <p className="slate-detail mono">
              Expected publisher on <code>{whepUrl}</code> or <code>{hlsUrl}</code>
            </p>
            <button
              type="button"
              className="ctrl-btn"
              onClick={() => {
                setMode("whep");
                setRetryTick((n) => n + 1);
              }}
            >
              RETRY STREAM
            </button>
          </div>
        )}
      </div>
    </article>
  );
}
