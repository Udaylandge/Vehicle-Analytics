import axios from "axios";

const RAW_BASE = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");

export const api = axios.create({
  baseURL: RAW_BASE,
  timeout: 8000,
});

export function getEventsStreamUrl() {
  return `${RAW_BASE}/api/stream/events`;
}

export async function fetchSummary(params = {}) {
  const { data } = await api.get("/api/analytics/summary", { params });
  return data;
}

export async function fetchEvents(params = {}) {
  const { data } = await api.get("/api/events", { params });
  return data;
}

export async function fetchTimeseries(params = {}) {
  const { data } = await api.get("/api/analytics/timeseries", { params });
  return data;
}

export async function fetchStreamInfo() {
  const { data } = await api.get("/api/stream-info");
  return data;
}
