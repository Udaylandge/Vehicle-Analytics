import { formatRelativeTime, formatUtcTooltip } from "../utils/formatters";

export default function SystemHealthPanel({ health }) {
  if (!health) {
    return (
      <article className="panel">
        <div className="panel-head">
          <h2>System Health</h2>
          <span className="mono muted">LOADING...</span>
        </div>
        <div className="empty-box mono">Awaiting backend health telemetry...</div>
      </article>
    );
  }

  const dbOk = health.database?.status === "connected";
  const mtxOk = Boolean(health.mediamtx?.reachable);
  const paths = health.mediamtx?.paths || {};
  const det = health.detector || {};
  const lastEv = health.last_event || {};

  return (
    <article className="panel">
      <div className="panel-head">
        <h2>System Health & Pipeline Telemetry</h2>
        <span className={`rec-tag ${dbOk && det.online ? "is-live" : "is-offline"}`}>
          {dbOk ? "API ONLINE" : "DEGRADED"}
        </span>
      </div>

      <div className="health-grid">
        <div className="mini-tile">
          <span className="tile-label">BACKEND UPTIME</span>
          <div className="mini-val mono">{health.backend?.uptime_seconds ?? 0}s</div>
        </div>

        <div className="mini-tile">
          <span className="tile-label">POSTGRESQL</span>
          <div className="mini-val mono">
            {dbOk ? `OK (${health.database?.latency_ms ?? 0} ms)` : "DISCONNECTED"}
          </div>
        </div>

        <div className="mini-tile">
          <span className="tile-label">DETECTOR HEARTBEAT</span>
          <div className="mini-val mono" title={det.last_heartbeat ? formatUtcTooltip(det.last_heartbeat) : ""}>
            {det.online
              ? `${det.pipeline_mode || "active"} (${det.age_seconds}s ago)`
              : det.age_seconds != null
                ? `STALE (${det.age_seconds}s)`
                : "NO HEARTBEAT"}
          </div>
        </div>

        <div className="mini-tile">
          <span className="tile-label">DETECTOR FPS / QUEUE</span>
          <div className="mini-val mono">
            {det.fps ?? 0} FPS · Q:{det.queue_depth ?? 0}
          </div>
        </div>

        <div className="mini-tile">
          <span className="tile-label">MEDIAMTX /vehicle</span>
          <div className="mini-val mono">
            {!mtxOk
              ? "UNREACHABLE"
              : paths.vehicle?.ready
                ? `READY (${paths.vehicle.tracks?.join(",") || "H264"})`
                : "OFFLINE"}
          </div>
        </div>

        <div className="mini-tile">
          <span className="tile-label">MEDIAMTX /annotated</span>
          <div className="mini-val mono">
            {!mtxOk
              ? "UNREACHABLE"
              : paths.annotated?.ready
                ? `READY (${paths.annotated.readers} readers)`
                : "NO PUBLISHER"}
          </div>
        </div>

        <div className="mini-tile">
          <span className="tile-label">LAST EVENT AGE</span>
          <div className="mini-val mono" title={lastEv.event_time ? formatUtcTooltip(lastEv.event_time) : ""}>
            {lastEv.event_time ? formatRelativeTime(lastEv.event_time) : "NONE"}
          </div>
        </div>
      </div>
    </article>
  );
}
