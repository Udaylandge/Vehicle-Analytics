export function titleCase(value) {
  if (!value) return "—";
  const str = String(value);
  return str.charAt(0).toUpperCase() + str.slice(1).replace(/_/g, " ");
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
  if (!isoString) return "—";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return "—";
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

export function toIsoOrUndefined(localDatetimeValue) {
  if (!localDatetimeValue) return undefined;
  const dt = new Date(localDatetimeValue);
  if (Number.isNaN(dt.getTime())) return undefined;
  return dt.toISOString();
}
