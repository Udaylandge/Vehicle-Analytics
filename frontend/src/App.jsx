import AnalyticsCharts from "./components/AnalyticsCharts";
import EventsLedger from "./components/EventsLedger";
import Header from "./components/Header";
import LiveStreamPlayer from "./components/LiveStreamPlayer";
import TelemetrySummary from "./components/TelemetrySummary";
import TickerStrip from "./components/TickerStrip";
import { useLiveAnalytics } from "./hooks/useLiveAnalytics";
import { useTheme } from "./hooks/useTheme";
import "./App.css";

export default function App() {
  const { theme, toggleTheme } = useTheme();
  const {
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
  } = useLiveAnalytics();

  return (
    <div className="room-shell">
      <Header
        cameraId={streamInfo?.camera_id}
        transport={transport}
        lastSynced={lastSynced}
        theme={theme}
        onToggleTheme={toggleTheme}
        onRefresh={refreshAll}
      />

      <TickerStrip events={summary.recent_events} />

      {error && (
        <div className="error-banner" role="alert">
          <span className="mono strong">TELEMETRY DISRUPTED:</span>
          <span>{error}</span>
          <button type="button" className="mini-btn" onClick={refreshAll}>
            RETRY
          </button>
        </div>
      )}

      <main className="control-grid">
        <section className="hero-asymmetric">
          <LiveStreamPlayer streamInfo={streamInfo} />
          <TelemetrySummary summary={summary} loading={loading} />
        </section>

        <AnalyticsCharts
          summary={summary}
          timeseries={timeseries}
          bucket={bucket}
          onBucketChange={setBucket}
          dateFrom={dateFrom}
          dateTo={dateTo}
          onDateFromChange={setDateFrom}
          onDateToChange={setDateTo}
          onClearDates={clearDateRange}
          loading={loading}
        />

        <EventsLedger
          eventsPage={eventsPage}
          filters={filters}
          onFilterChange={updateFilters}
          flashIds={flashIds}
          loading={loading}
        />
      </main>
    </div>
  );
}
