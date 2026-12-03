import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { getColorHex } from "../utils/colors";
import { formatBucketTick, formatHourLabel, formatUtcTooltip, titleCase } from "../utils/formatters";

const TOOLTIP_STYLE = {
  backgroundColor: "var(--surface)",
  border: "2px solid var(--ink)",
  borderRadius: "0px",
  boxShadow: "3px 3px 0 var(--ink)",
  color: "var(--ink)",
  fontFamily: "var(--mono)",
  fontSize: "0.78rem",
};

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export function ColorDistributionCard({ summary, loading, compact = false }) {
  const byColor = summary?.by_color || [];
  return (
    <article className={`panel chart-panel ${compact ? "chart-panel-compact" : ""}`}>
      <div className="panel-head">
        <h2>Color Distribution</h2>
        <span className="mono muted">PALETTE</span>
      </div>
      <div className={compact ? "chart-box chart-compact" : "chart-box"}>
        {loading ? (
          <div className="skeleton skeleton-chart" />
        ) : byColor.length === 0 ? (
          <div className="empty-box mono">NO CROSSINGS RECORDED</div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={byColor} margin={{ top: 8, right: 8, left: -20, bottom: 2 }}>
              <CartesianGrid stroke="var(--rule)" strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="color"
                tickFormatter={titleCase}
                tick={{ fill: "var(--ink)", fontSize: 10, fontFamily: "var(--mono)" }}
                axisLine={{ stroke: "var(--ink)", strokeWidth: 1.5 }}
                tickLine={false}
              />
              <YAxis
                allowDecimals={false}
                tick={{ fill: "var(--ink)", fontSize: 10, fontFamily: "var(--mono)" }}
                axisLine={{ stroke: "var(--ink)", strokeWidth: 1.5 }}
                tickLine={false}
              />
              <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ fill: "var(--paper-recessed)" }} />
              <Bar dataKey="count" name="Vehicles" maxBarSize={38}>
                {byColor.map((entry) => (
                  <Cell
                    key={entry.color}
                    fill={getColorHex(entry.color)}
                    stroke="#14110F"
                    strokeWidth={1.5}
                  />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </article>
  );
}

export function VehicleTypeCard({ summary, loading, compact = false }) {
  const byType = summary?.by_type || [];
  return (
    <article className={`panel chart-panel ${compact ? "chart-panel-compact" : ""}`}>
      <div className="panel-head">
        <h2>Type Distribution</h2>
        <span className="mono muted">BODY CLASS</span>
      </div>
      <div className={compact ? "chart-box chart-compact" : "chart-box"}>
        {loading ? (
          <div className="skeleton skeleton-chart" />
        ) : byType.length === 0 ? (
          <div className="empty-box mono">NO CLASSIFICATIONS YET</div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={byType} margin={{ top: 8, right: 8, left: -20, bottom: 2 }}>
              <CartesianGrid stroke="var(--rule)" strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="vehicle_type"
                tickFormatter={titleCase}
                tick={{ fill: "var(--ink)", fontSize: 10, fontFamily: "var(--mono)" }}
                axisLine={{ stroke: "var(--ink)", strokeWidth: 1.5 }}
                tickLine={false}
              />
              <YAxis
                allowDecimals={false}
                tick={{ fill: "var(--ink)", fontSize: 10, fontFamily: "var(--mono)" }}
                axisLine={{ stroke: "var(--ink)", strokeWidth: 1.5 }}
                tickLine={false}
              />
              <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ fill: "var(--paper-recessed)" }} />
              <Bar
                dataKey="count"
                name="Vehicles"
                fill="#F4A300"
                stroke="#14110F"
                strokeWidth={1.5}
                maxBarSize={42}
              />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </article>
  );
}

export function HistoricalFlowCard({
  timeseries,
  bucket,
  onBucketChange,
  dateFrom,
  dateTo,
  onDateFromChange,
  onDateToChange,
  onClearDates,
  loading,
}) {
  const series = timeseries || [];
  return (
    <article className="panel span-full">
      <div className="panel-head wrap-head">
        <div>
          <h2>Historical Traffic Flow</h2>
          <span className="mono muted">DATE-RANGE FILTERED TIME SERIES</span>
        </div>

        <div className="history-controls">
          <label className="date-field">
            <span className="mono">FROM</span>
            <input
              type="datetime-local"
              value={dateFrom}
              onChange={(e) => onDateFromChange(e.target.value)}
              aria-label="Filter from date and time"
            />
          </label>
          <label className="date-field">
            <span className="mono">TO</span>
            <input
              type="datetime-local"
              value={dateTo}
              onChange={(e) => onDateToChange(e.target.value)}
              aria-label="Filter to date and time"
            />
          </label>
          {(dateFrom || dateTo) && (
            <button type="button" className="mini-btn" onClick={onClearDates}>
              CLEAR
            </button>
          )}

          <div className="segmented-ctrl" role="group" aria-label="Time bucket resolution">
            {["minute", "hour", "day"].map((b) => (
              <button
                key={b}
                type="button"
                className={bucket === b ? "active" : ""}
                onClick={() => onBucketChange(b)}
              >
                {b.toUpperCase()}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="chart-box chart-tall">
        {loading ? (
          <div className="skeleton skeleton-chart" />
        ) : series.length === 0 ? (
          <div className="empty-box mono">NO TIME-SERIES DATA IN SELECTED WINDOW</div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={series} margin={{ top: 10, right: 16, left: -14, bottom: 4 }}>
              <CartesianGrid stroke="var(--rule)" strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="timestamp"
                tickFormatter={(val) => formatBucketTick(val, bucket)}
                tick={{ fill: "var(--ink)", fontSize: 11, fontFamily: "var(--mono)" }}
                axisLine={{ stroke: "var(--ink)", strokeWidth: 1.5 }}
                tickLine={false}
              />
              <YAxis
                allowDecimals={false}
                tick={{ fill: "var(--ink)", fontSize: 11, fontFamily: "var(--mono)" }}
                axisLine={{ stroke: "var(--ink)", strokeWidth: 1.5 }}
                tickLine={false}
              />
              <Tooltip
                contentStyle={TOOLTIP_STYLE}
                labelFormatter={(val) => formatBucketTick(val, bucket)}
              />
              <Area
                type="monotone"
                dataKey="in_count"
                name="Inbound"
                stroke="#2A9D5C"
                strokeWidth={2.2}
                fill="#2A9D5C"
                fillOpacity={0.22}
              />
              <Area
                type="monotone"
                dataKey="out_count"
                name="Outbound"
                stroke="#E5383B"
                strokeWidth={2.2}
                fill="#E5383B"
                fillOpacity={0.18}
              />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>
    </article>
  );
}

export function FlowInsightsHeatmapCard({ insights }) {
  const cells = insights?.heatmap || [];
  const lookup = new Map();
  let maxVal = 1;
  cells.forEach((c) => {
    lookup.set(`${c.dow}-${c.hour}`, c.count);
    if (c.count > maxVal) maxVal = c.count;
  });

  const busiest = insights?.busiest_hour;
  const delta = insights?.rate_delta_pct;
  const speed = insights?.speed_stats;

  return (
    <article className="panel span-full">
      <div className="panel-head wrap-head">
        <div>
          <h2>Peak-Hour & Flow Insights</h2>
          <span className="mono muted">24x7 WEEKDAY x HOUR ACTIVITY MATRIX (LOCAL TIME)</span>
        </div>
        {speed && speed.samples > 0 && (
          <span className="count-tag mono">
            SPEED EST: {speed.avg_kmh} AVG / {speed.max_kmh} MAX KM/H
          </span>
        )}
      </div>

      <div className="insights-kpis">
        <div className="mini-tile">
          <span className="tile-label">BUSIEST HOUR</span>
          <div className="mini-val mono" title={busiest ? formatUtcTooltip(busiest.hour_iso) : ""}>
            {busiest ? `${formatHourLabel(busiest.hour_iso)} (${busiest.count})` : "-"}
          </div>
        </div>
        <div className="mini-tile">
          <span className="tile-label">AVG VEHICLES / MIN</span>
          <div className="mini-val mono">{insights?.avg_vehicles_per_minute ?? 0}</div>
        </div>
        <div className="mini-tile">
          <span className="tile-label">CURRENT RATE (5M)</span>
          <div className="mini-val mono">{insights?.current_rate_per_min ?? 0} / min</div>
        </div>
        <div className="mini-tile">
          <span className="tile-label">VS LAST HOUR AVG</span>
          <div className="mini-val mono">
            {insights?.last_hour_avg_per_min ?? 0}/min
            {delta !== null && delta !== undefined && (
              <span className={`delta-chip ${delta >= 0 ? "delta-up" : "delta-down"}`}>
                {delta >= 0 ? `+${delta}%` : `${delta}%`}
              </span>
            )}
          </div>
        </div>
      </div>

      <div className="heatmap-scroll">
        <div className="heatmap-grid" role="img" aria-label="24 by 7 hourly traffic heatmap">
          <div className="heatmap-corner" />
          {Array.from({ length: 24 }).map((_, hr) => (
            <div key={hr} className="heatmap-hr mono">
              {String(hr).padStart(2, "0")}
            </div>
          ))}
          {WEEKDAYS.map((dayName, dow) => (
            <div key={dayName} className="heatmap-row">
              <div className="heatmap-day mono">{dayName}</div>
              {Array.from({ length: 24 }).map((_, hr) => {
                const cnt = lookup.get(`${dow}-${hr}`) || 0;
                const intensity = cnt === 0 ? 0 : Math.max(0.2, cnt / maxVal);
                return (
                  <div
                    key={hr}
                    className="heatmap-cell"
                    style={{
                      backgroundColor:
                        cnt === 0
                          ? "var(--paper-recessed)"
                          : `rgba(229, 56, 59, ${intensity.toFixed(2)})`,
                      color: intensity > 0.55 ? "#FAF8F5" : "var(--ink)",
                    }}
                    title={`${dayName} ${String(hr).padStart(2, "0")}:00 - ${cnt} vehicles`}
                  >
                    {cnt > 0 ? cnt : ""}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </article>
  );
}

export default function AnalyticsCharts({
  summary,
  timeseries,
  insights,
  bucket,
  onBucketChange,
  dateFrom,
  dateTo,
  onDateFromChange,
  onDateToChange,
  onClearDates,
  loading,
}) {
  return (
    <section className="analytics-grid" aria-label="Traffic analytics charts">
      <HistoricalFlowCard
        timeseries={timeseries}
        bucket={bucket}
        onBucketChange={onBucketChange}
        dateFrom={dateFrom}
        dateTo={dateTo}
        onDateFromChange={onDateFromChange}
        onDateToChange={onDateToChange}
        onClearDates={onClearDates}
        loading={loading}
      />
      <FlowInsightsHeatmapCard insights={insights} />
      <ColorDistributionCard summary={summary} loading={loading} />
      <VehicleTypeCard summary={summary} loading={loading} />
    </section>
  );
}
