import { formatTimeShort } from "../utils/formatters";

export default function Header({
  cameraId,
  transport,
  lastSynced,
  theme,
  onToggleTheme,
  onRefresh,
}) {
  const statusLabel =
    transport === "sse"
      ? "SSE LIVE"
      : transport === "polling"
        ? "POLLING"
        : transport === "offline"
          ? "OFFLINE"
          : "LINKING";

  return (
    <header className="control-header">
      <div className="brand-block">
        <div className="brand-kicker">
          <span className="kicker-tag">ELANSOL // SECTOR-01</span>
          <span className="kicker-cam">CAM: {cameraId || "cam_1"}</span>
        </div>
        <h1>Vehicle Analytics Control Room</h1>
      </div>

      <div className="header-controls">
        <div className="sync-readout" aria-live="polite">
          <span className="sync-label">SYNC</span>
          <span className="sync-value">{formatTimeShort(lastSynced)}</span>
        </div>

        <span className={`status-pill status-${transport}`}>
          <span className="status-led" aria-hidden="true" />
          {statusLabel}
        </span>

        <button
          type="button"
          className="ctrl-btn"
          onClick={onRefresh}
          aria-label="Refresh analytics data"
        >
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path
              d="M14 8a6 6 0 1 1-1.76-4.24M14 2v3.5h-3.5"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="square"
            />
          </svg>
          SYNC
        </button>

        <button
          type="button"
          className="ctrl-btn"
          onClick={onToggleTheme}
          aria-pressed={theme === "night"}
          aria-label="Toggle night shift theme"
        >
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            {theme === "night" ? (
              <circle cx="8" cy="8" r="3.5" stroke="currentColor" strokeWidth="1.8" />
            ) : (
              <path
                d="M12.5 9.8A5.2 5.2 0 0 1 6.2 3.5a5.2 5.2 0 1 0 6.3 6.3Z"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinejoin="round"
              />
            )}
          </svg>
          {theme === "night" ? "DAY SHIFT" : "NIGHT SHIFT"}
        </button>
      </div>
    </header>
  );
}
