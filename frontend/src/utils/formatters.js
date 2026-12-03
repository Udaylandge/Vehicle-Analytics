export function titleCase(value) {
  if (!value) return "-";
  const str = String(value);
  return str.charAt(0).toUpperCase() + str.slice(1).replace(/_/g, " ");
}

export function formatUtcTooltip(isoString) {
  if (!isoString) return "UTC: --";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "UTC: --";
  return `UTC: ${dt.toISOString().replace("T", " ").slice(0, 19)}Z`;
}

export function formatTimeShort(isoString) {
  if (!isoString) return "--:--:--";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "--:--:--";
  return dt.toLocaleTimeString([], {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function formatDateTime(isoString) {
  if (!isoString) return "-";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "-";
  return dt.toLocaleString([], {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function formatRelativeTime(isoString, nowMs = Date.now()) {
  if (!isoString) return "-";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "-";
  const diffSec = Math.max(0, Math.floor((nowMs - dt.getTime()) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  return `${diffDay}d ago`;
}

export function formatBucketTick(isoString, bucket) {
  if (!isoString) return "";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "";
  if (bucket === "day") {
    return dt.toLocaleDateString([], { month: "short", day: "numeric" });
  }
  return dt.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function formatHourLabel(isoString) {
  if (!isoString) return "-";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "-";
  return dt.toLocaleString([], {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function toIsoOrUndefined(localDatetimeValue) {
  if (!localDatetimeValue) return undefined;
  const dt = new Date(localDatetimeValue);
  if (Number.isNaN(dt.getTime())) return undefined;
  return dt.toISOString();
}
