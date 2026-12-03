import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchEvents,
  fetchStreamInfo,
  fetchSummary,
  fetchTimeseries,
  getEventsStreamUrl,
} from "../api/client";
import { toIsoOrUndefined } from "../utils/formatters";

const EMPTY_SUMMARY = {
  total_vehicles: 0,
  by_type: [],
  by_color: [],
  by_direction: [],
  recent_events: [],
};

export function useLiveAnalytics() {
  const [summary, setSummary] = useState(EMPTY_SUMMARY);
  const [eventsPage, setEventsPage] = useState({ total: 0, events: [], limit: 15, offset: 0 });
  const [timeseries, setTimeseries] = useState([]);
  const [streamInfo, setStreamInfo] = useState(null);

  const [bucket, setBucket] = useState("minute");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [filters, setFilters] = useState({
    type: "",
    color: "",
    direction: "",
    limit: 15,
    offset: 0,
  });

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [transport, setTransport] = useState("connecting"); // sse | polling | offline
  const [lastSynced, setLastSynced] = useState(null);
  const [flashIds, setFlashIds] = useState(() => new Set());

  const flashTimers = useRef(new Map());
  const refreshRef = useRef(null);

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

  const refreshAll = useCallback(async () => {
    const isoFrom = toIsoOrUndefined(dateFrom);
    const isoTo = toIsoOrUndefined(dateTo);

    try {
      const [sumRes, evRes, tsRes, streamRes] = await Promise.all([
        fetchSummary({ from: isoFrom, to: isoTo }),
        fetchEvents({
          limit: filters.limit,
          offset: filters.offset,
          type: filters.type || undefined,
          color: filters.color || undefined,
          direction: filters.direction || undefined,
          from: isoFrom,
          to: isoTo,
        }),
        fetchTimeseries({ bucket, from: isoFrom, to: isoTo }),
        fetchStreamInfo().catch(() => null),
      ]);

      setSummary(sumRes);
      setEventsPage(evRes);
      setTimeseries(tsRes.series || []);
      if (streamRes) setStreamInfo(streamRes);
      setError(null);
      setLastSynced(new Date().toISOString());
      setTransport((prev) => (prev === "sse" ? "sse" : "polling"));
    } catch (err) {
      setError(err?.response?.data?.error?.message || "Backend API unreachable");
      setTransport("offline");
    } finally {
      setLoading(false);
    }
  }, [bucket, dateFrom, dateTo, filters]);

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
        refreshRef.current?.();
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

      es.onopen = () => {
        setTransport("sse");
        stopPolling();
      };

      es.addEventListener("vehicle", (msg) => {
        try {
          const ev = JSON.parse(msg.data);
          triggerFlash(ev.id);
          setLastSynced(new Date().toISOString());
          refreshRef.current?.();
        } catch {
          // Ignore malformed SSE payload
        }
      });

      es.onerror = () => {
        setTransport((prev) => (prev === "offline" ? "offline" : "polling"));
        startPolling();
      };
    } else {
      startPolling();
    }

    // Periodic stream-info check so live video indicator stays accurate
    const streamCheckId = setInterval(() => {
      fetchStreamInfo()
        .then(setStreamInfo)
        .catch(() => {});
    }, 5000);

    return () => {
      if (es) es.close();
      stopPolling();
      clearInterval(streamCheckId);
    };
  }, [triggerFlash]);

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
    summary,
    eventsPage,
    timeseries,
    streamInfo,
    bucket,
    setBucket,
    dateFrom,
    setDateFrom,
    dateTo,
    setDateTo,
    clearDateRange,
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
