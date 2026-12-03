import { formatTimeShort, formatUtcTooltip } from "../utils/formatters";

export default function Header({
  cameras,
  cameraId,
  onCameraChange,
  transport,
  lastSynced,
  theme,
  onToggleTheme,
  onRefresh,
  onToggleKiosk,
  onShowHelp,
  onDownloadReport,
  onSeedDemo,
  seedingDemo,
  activeAlertsCount,
  onToggleSidebar,
  sidebarCollapsed,
}) {
  const statusLabel =
    transport === "sse"
      ? "LIVE (SSE)"
      : transport === "polling"
        ? "POLLING"
        : transport === "offline"
          ? "OFFLINE"
          : "LINKING";

  const statusTooltip =
    transport === "sse"
      ? "Server-Sent Events (/api/stream/events) connected for real-time push updates"
      : transport === "polling"
        ? "HTTP polling fallback every 3s because SSE stream is unavailable or reconnecting"
        : transport === "offline"
          ? "Backend API is unreachable"
          : "Establishing live telemetry channel";

  const camList = cameras && cameras.length > 0 ? cameras : [{ camera_id: cameraId || "cam_1", name: "Sector-01" }];

  return (
    <header className="control-header">
      <div className="header-left">
        <button
          type="button"
          className="mini-btn rail-toggle-btn"
          onClick={onToggleSidebar}
          aria-label="Toggle navigation rail"
          title={sidebarCollapsed ? "Expand navigation" : "Collapse navigation"}
        >
          {sidebarCollapsed ? "MENU" : "HIDE"}
        </button>

        <div className="brand-block">
          <div className="brand-kicker">
            <span className="kicker-tag">ELANSOL // CTRL</span>
            <label className="cam-select-wrap">
              <span className="sr-only">Camera</span>
              <select
                className="cam-select mono"
                value={cameraId}
                onChange={(e) => onCameraChange(e.target.value)}
                aria-label="Select camera feed"
              >
                {camList.map((cam) => (
                  <option key={cam.camera_id} value={cam.camera_id}>
                    {cam.camera_id} - {cam.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <h1>Vehicle Analytics Control Room</h1>
        </div>
      </div>

      <div className="header-controls">
        <div className="sync-readout" aria-live="polite" title={formatUtcTooltip(lastSynced)}>
          <span className="sync-label">SYNC</span>
          <span className="sync-value">{formatTimeShort(lastSynced)}</span>
        </div>

        <span className={`status-pill status-${transport}`} title={statusTooltip}>
          <span className="status-led" aria-hidden="true" />
          {statusLabel}
        </span>

        {activeAlertsCount > 0 && (
          <span className="alert-count-pill mono" title="Active system or traffic alerts">
            {activeAlertsCount} ALERT{activeAlertsCount > 1 ? "S" : ""}
          </span>
        )}

        <button
          type="button"
          className="ctrl-btn"
          onClick={onSeedDemo}
          disabled={seedingDemo}
          title="Seed synthetic 24h demo history"
        >
          {seedingDemo ? "SEEDING..." : "DEMO SEED"}
        </button>

        <button
          type="button"
          className="ctrl-btn"
          onClick={onDownloadReport}
          title="Download HTML/PDF summary report"
        >
          REPORT
        </button>

        <button
          type="button"
          className="ctrl-btn"
          onClick={onToggleKiosk}
          title="Toggle TV / Kiosk mode (K)"
        >
          KIOSK
        </button>

        <button
          type="button"
          className="ctrl-btn"
          onClick={onRefresh}
          aria-label="Refresh analytics data"
          title="Refresh data (R)"
        >
          SYNC
        </button>

        <button
          type="button"
          className="ctrl-btn"
          onClick={onToggleTheme}
          aria-pressed={theme === "night"}
          aria-label="Toggle night shift theme"
          title="Toggle theme (T)"
        >
          {theme === "night" ? "DAY" : "NIGHT"}
        </button>

        <button
          type="button"
          className="mini-btn"
          onClick={onShowHelp}
          aria-label="Keyboard shortcuts"
          title="Keyboard shortcuts (?)"
        >
          ?
        </button>
      </div>
    </header>
  );
}
