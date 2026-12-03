import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchAlerts,
  fetchCameraConfig,
  fetchCameras,
  fetchEvents,
  fetchInsights,
  fetchStreamInfo,
  fetchSummary,
  fetchSystemHealth,
  fetchTimeseries,
  getEventsStreamUrl,
} from "../api/client";
import { toIsoOrUndefined } from "../utils/formatters";

const EMPTY_SUMMARY = {
  total_vehicles: 0,
  by_type: [],
  by_color: [],
  by_direction: [],
  speed_stats: { avg_kmh: null, max_kmh: null, samples: 0 },
  recent_events: [],
};

export function useLiveAnalytics() {
  const [cameras, setCameras] = useState([]);
  const [cameraId, setCameraId] = useState("cam_1");
  const [cameraConfig, setCameraConfig] = useState(null);

  const [summary, setSummary] = useState(EMPTY_SUMMARY);
  const [eventsPage, setEventsPage] = useState({ total: 0, events: [], limit: 20, offset: 0 });
  const [timeseries, setTimeseries] = useState([]);
  const [insights, setInsights] = useState(null);
  const [streamInfo, setStreamInfo] = useState(null);
  const [alertsData, setAlertsData] = useState({ rules: [], active_alerts: [] });
  const [systemHealth, setSystemHealth] = useState(null);

  const [bucket, setBucket] = useState("minute");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [livePaused, setLivePaused] = useState(false);

  const [filters, setFilters] = useState({
    search: "",
    type: "",
    color: "",
    direction: "",
    sort_by: "event_time",
    sort_dir: "desc",
    limit: 20,
    offset: 0,
  });

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [transport, setTransport] = useState("connecting"); // sse | polling | offline | connecting
  const [lastSynced, setLastSynced] = useState(null);
  const [flashIds, setFlashIds] = useState(() => new Set());

  const flashTimers = useRef(new Map());
  const refreshRef = useRef(null);
  const esRef = useRef(null);
  const livePausedRef = useRef(false);

  useEffect(() => {
    livePausedRef.current = livePaused;
  }, [livePaused]);

  const triggerFlash = useCallback((id) => {
    if (!id) return;
    setFlashIds((prev) => {
      const next = new Set(prev);
      next.add(id);
      return next;
    });
    const existing = flashTimers.current.get(id);
    if (existing) clearTimeout(existing);
    const timer = setTimeout(() => {
      setFlashIds((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
      flashTimers.current.delete(id);
    }, 1600);
    flashTimers.current.set(id, timer);
  }, []);

  const refreshMetadata = useCallback(async () => {
    try {
      const [cams, cfg] = await Promise.all([
        fetchCameras().catch(() => []),
        fetchCameraConfig(cameraId).catch(() => null),
      ]);
      if (cams.length > 0) setCameras(cams);
      if (cfg) setCameraConfig(cfg);
    } catch {
      // Non-fatal metadata fetch
    }
  }, [cameraId]);

  const refreshAll = useCallback(async () => {
    const isoFrom = toIsoOrUndefined(dateFrom);
    const isoTo = toIsoOrUndefined(dateTo);
    const tzOffset = -new Date().getTimezoneOffset();

    try {
      const [sumRes, evRes, tsRes, insRes, streamRes, alRes, healthRes] = await Promise.all([
        fetchSummary({ from: isoFrom, to: isoTo, camera_id: cameraId }),
        fetchEvents({
          camera_id: cameraId,
          limit: filters.limit,
          offset: filters.offset,
          search: filters.search || undefined,
          type: filters.type || undefined,
          color: filters.color || undefined,
          direction: filters.direction || undefined,
          sort_by: filters.sort_by,
          sort_dir: filters.sort_dir,
          from: isoFrom,
          to: isoTo,
        }),
        fetchTimeseries({ bucket, from: isoFrom, to: isoTo, camera_id: cameraId }),
        fetchInsights({ from: isoFrom, to: isoTo, camera_id: cameraId, tz_offset: tzOffset }).catch(() => null),
        fetchStreamInfo({ camera_id: cameraId }).catch(() => null),
        fetchAlerts({ camera_id: cameraId }).catch(() => ({ rules: [], active_alerts: [] })),
        fetchSystemHealth({ camera_id: cameraId }).catch(() => null),
      ]);

      setSummary(sumRes);
      setEventsPage(evRes);
      setTimeseries(tsRes.series || []);
      if (insRes) setInsights(insRes);
      if (streamRes) setStreamInfo(streamRes);
      if (alRes) setAlertsData(alRes);
      if (healthRes) setSystemHealth(healthRes);
      setError(null);
      setLastSynced(new Date().toISOString());

      const esOpen = esRef.current && esRef.current.readyState === EventSource.OPEN;
      setTransport(esOpen ? "sse" : (prev) => (prev === "sse" ? "sse" : "polling"));
    } catch (err) {
      setError(err?.response?.data?.error?.message || "Backend API unreachable");
      setTransport("offline");
    } finally {
      setLoading(false);
    }
  }, [bucket, cameraId, dateFrom, dateTo, filters]);

  useEffect(() => {
    const id = setTimeout(() => {
      refreshMetadata();
    }, 0);
    return () => clearTimeout(id);
  }, [refreshMetadata]);

  useEffect(() => {
    refreshRef.current = refreshAll;
    const id = setTimeout(() => {
      refreshAll();
    }, 0);
    return () => clearTimeout(id);
  }, [refreshAll]);

  // Primary live channel: Server-Sent Events with automatic polling fallback.
  useEffect(() => {
    let es;
    let pollId = null;

    const startPolling = () => {
      if (pollId !== null) return;
      pollId = setInterval(() => {
        if (!livePausedRef.current) {
          refreshRef.current?.();
        }
      }, 3000);
    };

    const stopPolling = () => {
      if (pollId !== null) {
        clearInterval(pollId);
        pollId = null;
      }
    };

    if (typeof EventSource !== "undefined") {
      es = new EventSource(getEventsStreamUrl());
      esRef.current = es;

      es.onopen = () => {
        setTransport("sse");
        stopPolling();
      };

      es.addEventListener("vehicle", (msg) => {
        try {
          const ev = JSON.parse(msg.data);
          if (ev.camera_id && ev.camera_id !== cameraId) return;
          triggerFlash(ev.id);
          setLastSynced(new Date().toISOString());
          if (!livePausedRef.current) {
            refreshRef.current?.();
          }
        } catch {
          // Ignore malformed SSE payload
        }
      });

      es.onerror = () => {
        if (es.readyState === EventSource.CLOSED) {
          setTransport("polling");
          startPolling();
        } else {
          // EventSource is reconnecting; fall back to polling until it reopens.
          setTransport((prev) => (prev === "offline" ? "offline" : "polling"));
          startPolling();
        }
      };
    } else {
      startPolling();
    }

    // Periodic health + stream-info refresh every 5s even when SSE is idle
    const metaInterval = setInterval(() => {
      fetchStreamInfo({ camera_id: cameraId }).then(setStreamInfo).catch(() => {});
      fetchAlerts({ camera_id: cameraId }).then(setAlertsData).catch(() => {});
      fetchSystemHealth({ camera_id: cameraId }).then(setSystemHealth).catch(() => {});
    }, 5000);

    return () => {
      if (es) es.close();
      esRef.current = null;
      stopPolling();
      clearInterval(metaInterval);
    };
  }, [cameraId, triggerFlash]);

  const updateFilters = useCallback((patch) => {
    setFilters((prev) => ({
      ...prev,
      ...patch,
      offset: patch.offset !== undefined ? patch.offset : 0,
    }));
  }, []);

  const clearDateRange = useCallback(() => {
    setDateFrom("");
    setDateTo("");
  }, []);

  return {
    cameras,
    cameraId,
    setCameraId,
    cameraConfig,
    setCameraConfig,
    refreshMetadata,
    summary,
    eventsPage,
    timeseries,
    insights,
    streamInfo,
    alertsData,
    systemHealth,
    bucket,
    setBucket,
    dateFrom,
    setDateFrom,
    dateTo,
    setDateTo,
    clearDateRange,
    livePaused,
    setLivePaused,
    filters,
    updateFilters,
    loading,
    error,
    transport,
    lastSynced,
    flashIds,
    refreshAll,
  };
}
