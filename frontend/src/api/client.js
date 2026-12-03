import axios from "axios";

const RAW_BASE = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");

export const api = axios.create({
  baseURL: RAW_BASE,
  timeout: 8000,
});

export function getEventsStreamUrl() {
  return `${RAW_BASE}/api/stream/events`;
}

export function getMediaUrl(path) {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  const clean = path.startsWith("/") ? path : `/${path}`;
  return `${RAW_BASE}${clean}`;
}

export function getEventsExportUrl(params = {}) {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([key, val]) => {
    if (val !== undefined && val !== null && val !== "") {
      qs.set(key, String(val));
    }
  });
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return `${RAW_BASE}/api/events/export${suffix}`;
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

export async function fetchInsights(params = {}) {
  const { data } = await api.get("/api/analytics/insights", { params });
  return data;
}

export async function fetchStreamInfo(params = {}) {
  const { data } = await api.get("/api/stream-info", { params });
  return data;
}

export async function fetchCameras() {
  const { data } = await api.get("/api/cameras");
  return data.cameras || [];
}

export async function createCamera(payload) {
  const { data } = await api.post("/api/cameras", payload);
  return data.camera;
}

export async function fetchCameraConfig(cameraId) {
  const { data } = await api.get(`/api/cameras/${encodeURIComponent(cameraId)}/config`);
  return data;
}

export async function updateCameraConfig(cameraId, payload) {
  const { data } = await api.put(`/api/cameras/${encodeURIComponent(cameraId)}/config`, payload);
  return data;
}

export async function fetchAlerts(params = {}) {
  const { data } = await api.get("/api/alerts", { params });
  return data;
}

export async function createAlertRule(payload) {
  const { data } = await api.post("/api/alerts/rules", payload);
  return data.rule;
}

export async function updateAlertRule(ruleId, payload) {
  const { data } = await api.patch(`/api/alerts/rules/${ruleId}`, payload);
  return data.rule;
}

export async function deleteAlertRule(ruleId) {
  const { data } = await api.delete(`/api/alerts/rules/${ruleId}`);
  return data;
}

export async function fetchSystemHealth(params = {}) {
  const { data } = await api.get("/api/health/system", { params });
  return data;
}

export async function seedDemoEvents(payload = {}) {
  const { data } = await api.post("/api/demo/seed", payload);
  return data;
}
