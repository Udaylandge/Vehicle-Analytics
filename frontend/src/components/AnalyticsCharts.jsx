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
import { formatBucketTick, titleCase } from "../utils/formatters";

const TOOLTIP_STYLE = {
  backgroundColor: "var(--surface)",
  border: "2px solid var(--ink)",
  borderRadius: "0px",
  boxShadow: "3px 3px 0 var(--ink)",
  color: "var(--ink)",
  fontFamily: "var(--mono)",
  fontSize: "0.8rem",
};

export default function AnalyticsCharts({
  summary,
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
  const byColor = summary?.by_color || [];
  const byType = summary?.by_type || [];
  const series = timeseries || [];

  return (
    <section className="analytics-grid" aria-label="Traffic analytics charts">
      <article className="panel">
        <div className="panel-head">
          <h2>Color Distribution</h2>
          <span className="mono muted">CANONICAL PALETTE</span>
        </div>
        <div className="chart-box">
          {loading ? (
            <div className="skeleton skeleton-chart" />
          ) : byColor.length === 0 ? (
            <div className="empty-box mono">NO CROSSINGS RECORDED</div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={byColor} margin={{ top: 10, right: 12, left: -16, bottom: 4 }}>
                <CartesianGrid stroke="var(--rule)" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="color"
                  tickFormatter={titleCase}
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
                <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ fill: "var(--paper-recessed)" }} />
                <Bar dataKey="count" name="Vehicles" maxBarSize={44}>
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

      <article className="panel">
        <div className="panel-head">
          <h2>Vehicle Classification</h2>
          <span className="mono muted">BY BODY TYPE</span>
        </div>
        <div className="chart-box">
          {loading ? (
            <div className="skeleton skeleton-chart" />
          ) : byType.length === 0 ? (
            <div className="empty-box mono">NO CLASSIFICATIONS YET</div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={byType} margin={{ top: 10, right: 12, left: -16, bottom: 4 }}>
                <CartesianGrid stroke="var(--rule)" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="vehicle_type"
                  tickFormatter={titleCase}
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
                <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ fill: "var(--paper-recessed)" }} />
                <Bar
                  dataKey="count"
                  name="Vehicles"
                  fill="#F4A300"
                  stroke="#14110F"
                  strokeWidth={1.5}
                  maxBarSize={48}
                />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </article>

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
    </section>
  );
}
