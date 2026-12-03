import { formatDateTime, formatHourLabel, titleCase } from "./formatters";

function escapeHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function buildReportHtml({ cameraId, dateFrom, dateTo, summary, insights }) {
  const total = summary?.total_vehicles || 0;
  const byDir = summary?.by_direction || [];
  const inCount = byDir.find((d) => d.direction === "in")?.count || 0;
  const outCount = byDir.find((d) => d.direction === "out")?.count || 0;
  const byType = summary?.by_type || [];
  const byColor = summary?.by_color || [];
  const busiest = insights?.busiest_hour;
  const avgMin = insights?.avg_vehicles_per_minute ?? 0;
  const speed = summary?.speed_stats;

  const typeRows = byType
    .map(
      (r) =>
        `<tr><td>${escapeHtml(titleCase(r.vehicle_type))}</td><td>${r.count}</td><td>${
          total > 0 ? ((r.count / total) * 100).toFixed(1) : "0.0"
        }%</td></tr>`
    )
    .join("");

  const colorRows = byColor
    .map(
      (r) =>
        `<tr><td>${escapeHtml(titleCase(r.color))}</td><td>${r.count}</td><td>${
          total > 0 ? ((r.count / total) * 100).toFixed(1) : "0.0"
        }%</td></tr>`
    )
    .join("");

  const rangeText =
    dateFrom || dateTo
      ? `${dateFrom ? formatDateTime(new Date(dateFrom).toISOString()) : "Start"} to ${
          dateTo ? formatDateTime(new Date(dateTo).toISOString()) : "Now"
        }`
      : "All Recorded History";

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>VehicleAnalytics Summary Report - ${escapeHtml(cameraId)}</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; color: #14110f; background: #fff; margin: 32px; }
  h1, h2 { margin: 0 0 8px; }
  .meta { color: #5a534c; font-family: monospace; font-size: 13px; margin-bottom: 24px; }
  .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 24px; }
  .kpi { border: 2px solid #14110f; padding: 12px; }
  .kpi-label { font-family: monospace; font-size: 11px; color: #5a534c; }
  .kpi-val { font-size: 24px; font-weight: 700; margin-top: 4px; }
  .tables { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
  table { width: 100%; border-collapse: collapse; margin-top: 8px; }
  th, td { border: 1px solid #c8bfb0; padding: 8px 10px; text-align: left; font-size: 13px; }
  th { background: #14110f; color: #efe9dd; font-family: monospace; font-size: 11px; }
  @media print { body { margin: 16px; } }
</style>
</head>
<body>
  <h1>Elansol // Vehicle Analytics Report</h1>
  <div class="meta">
    Camera: ${escapeHtml(cameraId || "cam_1")} | Window: ${escapeHtml(rangeText)} | Generated: ${escapeHtml(
      new Date().toLocaleString()
    )}
  </div>
  <div class="kpis">
    <div class="kpi"><div class="kpi-label">TOTAL VEHICLES</div><div class="kpi-val">${total}</div></div>
    <div class="kpi"><div class="kpi-label">INBOUND / OUTBOUND</div><div class="kpi-val">${inCount} / ${outCount}</div></div>
    <div class="kpi"><div class="kpi-label">AVG FLOW RATE</div><div class="kpi-val">${avgMin} / min</div></div>
    <div class="kpi"><div class="kpi-label">BUSIEST HOUR</div><div class="kpi-val">${
      busiest ? `${escapeHtml(formatHourLabel(busiest.hour_iso))} (${busiest.count})` : "-"
    }</div></div>
  </div>
  ${
    speed && speed.samples > 0
      ? `<p style="font-family:monospace;font-size:12px;">Estimated Speed (2-line calibration, ${speed.samples} samples): Avg ${speed.avg_kmh} km/h | Max ${speed.max_kmh} km/h</p>`
      : ""
  }
  <div class="tables">
    <div>
      <h2>Vehicle Type Breakdown</h2>
      <table><thead><tr><th>TYPE</th><th>COUNT</th><th>SHARE</th></tr></thead><tbody>${
        typeRows || '<tr><td colspan="3">No data</td></tr>'
      }</tbody></table>
    </div>
    <div>
      <h2>Color Distribution</h2>
      <table><thead><tr><th>COLOR</th><th>COUNT</th><th>SHARE</th></tr></thead><tbody>${
        colorRows || '<tr><td colspan="3">No data</td></tr>'
      }</tbody></table>
    </div>
  </div>
</body>
</html>`;
}

export function downloadSummaryReport(opts) {
  const html = buildReportHtml(opts);
  const blob = new Blob([html], { type: "text/html;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `vehicle-report-${opts.cameraId || "cam_1"}-${new Date().toISOString().slice(0, 10)}.html`;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function printSummaryReport(opts) {
  const html = buildReportHtml(opts);
  const win = window.open("", "_blank", "noopener,noreferrer");
  if (!win) {
    downloadSummaryReport(opts);
    return;
  }
  win.document.write(html);
  win.document.close();
  win.focus();
  setTimeout(() => win.print(), 250);
}
