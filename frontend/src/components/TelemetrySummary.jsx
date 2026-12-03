import CountUp from "./CountUp";
import ColorSpectrumBar from "./ColorSpectrumBar";
import { getColorHex } from "../utils/colors";
import { titleCase } from "../utils/formatters";

export default function TelemetrySummary({ summary, insights, loading }) {
  const byDirection = summary?.by_direction || [];
  const inCount = byDirection.find((d) => d.direction === "in")?.count || 0;
  const outCount = byDirection.find((d) => d.direction === "out")?.count || 0;
  const topType = summary?.by_type?.[0];
  const topColor = summary?.by_color?.[0];
  const speedStats = summary?.speed_stats;
  const avgRate = insights?.avg_vehicles_per_minute ?? 0;

  return (
    <aside className="panel telemetry-panel" aria-label="Live traffic summary">
      <div className="panel-head">
        <h2>Crossing Telemetry</h2>
        <span className="mono muted">LOCAL / UTC AGGREGATE</span>
      </div>

      <div className="hero-counter-row">
        <div className="hero-counter-box">
          <span className="tile-label">TOTAL VEHICLES COUNTED</span>
          {loading ? (
            <div className="skeleton skeleton-hero" />
          ) : (
            <div className="hero-numeral mono">
              <CountUp value={summary?.total_vehicles || 0} />
            </div>
          )}
        </div>
        <div className="rate-callout">
          <span className="tile-label">FLOW AVG</span>
          <div className="rate-num mono">{avgRate}/min</div>
          <span className="tile-label">
            NOW: {insights?.current_rate_per_min ?? 0}/min
          </span>
        </div>
      </div>

      <div className="direction-grid">
        <div className="dir-tile dir-tile-in">
          <span className="tile-label">INBOUND</span>
          <div className="dir-row">
            <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <path
                d="M10 3v12m0 0-4.5-4.5M10 15l4.5-4.5"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="square"
              />
            </svg>
            <span className="dir-num mono">
              <CountUp value={inCount} />
            </span>
          </div>
        </div>

        <div className="dir-tile dir-tile-out">
          <span className="tile-label">OUTBOUND</span>
          <div className="dir-row">
            <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
              <path
                d="M10 17V5m0 0L5.5 9.5M10 5l4.5 4.5"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="square"
              />
            </svg>
            <span className="dir-num mono">
              <CountUp value={outCount} />
            </span>
          </div>
        </div>
      </div>

      <div className="mini-tiles-grid">
        <div className="mini-tile">
          <span className="tile-label">DOMINANT TYPE</span>
          <div className="mini-val">
            <span>{topType ? titleCase(topType.vehicle_type) : "-"}</span>
            {topType && <span className="mono muted">({topType.count})</span>}
          </div>
        </div>
        <div className="mini-tile">
          <span className="tile-label">DOMINANT COLOR</span>
          <div className="mini-val">
            {topColor && (
              <span
                className="inline-swatch"
                style={{ backgroundColor: getColorHex(topColor.color) }}
                aria-hidden="true"
              />
            )}
            <span>{topColor ? titleCase(topColor.color) : "-"}</span>
          </div>
        </div>
      </div>

      {speedStats && speedStats.samples > 0 && (
        <div className="mini-tiles-grid">
          <div className="mini-tile">
            <span className="tile-label">SPEED AVG (ESTIMATE)</span>
            <div className="mini-val mono">{speedStats.avg_kmh} km/h</div>
          </div>
          <div className="mini-tile">
            <span className="tile-label">SPEED MAX (ESTIMATE)</span>
            <div className="mini-val mono">{speedStats.max_kmh} km/h</div>
          </div>
        </div>
      )}

      <ColorSpectrumBar byColor={summary?.by_color} total={summary?.total_vehicles || 0} />
    </aside>
  );
}
