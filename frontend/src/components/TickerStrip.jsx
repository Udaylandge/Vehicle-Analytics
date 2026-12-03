import { getColorHex } from "../utils/colors";
import { formatRelativeTime, formatTimeShort, formatUtcTooltip } from "../utils/formatters";

export default function TickerStrip({ events }) {
  const items = (events || []).slice(0, 12);

  return (
    <section className="ticker-bar" aria-label="Latest vehicle crossings">
      <div className="ticker-label">LIVE LOG</div>
      <div className="ticker-viewport">
        {items.length === 0 ? (
          <div className="ticker-empty">
            Awaiting line-crossing telemetry from pipeline...
          </div>
        ) : (
          <div className="ticker-track">
            {items.map((ev) => (
              <span key={ev.id} className="ticker-item" title={formatUtcTooltip(ev.event_time)}>
                <span
                  className="ticker-swatch"
                  style={{ backgroundColor: getColorHex(ev.color) }}
                  aria-hidden="true"
                />
                <span className="mono">#{ev.track_id}</span>
                <span>{String(ev.vehicle_type).toUpperCase()}</span>
                <span className="muted">{String(ev.color).toUpperCase()}</span>
                <span className={`ticker-dir dir-${ev.direction}`}>
                  {ev.direction === "in" ? "IN" : ev.direction === "out" ? "OUT" : "UNK"}
                </span>
                <span className="muted mono">
                  {formatTimeShort(ev.event_time)} ({formatRelativeTime(ev.event_time)})
                </span>
              </span>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
