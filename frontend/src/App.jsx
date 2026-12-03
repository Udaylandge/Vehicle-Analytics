import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { seedDemoEvents } from "./api/client";
import AlertsBanner from "./components/AlertsBanner";
import {
  ColorDistributionCard,
  FlowInsightsHeatmapCard,
  HistoricalFlowCard,
  VehicleTypeCard,
} from "./components/AnalyticsCharts";
import EventsLedger from "./components/EventsLedger";
import Header from "./components/Header";
import LiveStreamPlayer from "./components/LiveStreamPlayer";
import SettingsPanel from "./components/SettingsPanel";
import ShortcutsModal from "./components/ShortcutsModal";
import SnapshotModal from "./components/SnapshotModal";
import SystemHealthPanel from "./components/SystemHealthPanel";
import TelemetrySummary from "./components/TelemetrySummary";
import TickerStrip from "./components/TickerStrip";
import { useLiveAnalytics } from "./hooks/useLiveAnalytics";
import { useTheme } from "./hooks/useTheme";
import { downloadSummaryReport, printSummaryReport } from "./utils/reportExport";
import "./App.css";

const NAV_ITEMS = [
  { id: "overview", label: "Overview", code: "01" },
  { id: "live", label: "Live Feed", code: "02" },
  { id: "history", label: "History", code: "03" },
  { id: "events", label: "Events", code: "04" },
  { id: "settings", label: "Settings", code: "05" },
];

export default function App() {
  const { theme, toggleTheme } = useTheme();
  const {
    cameras,
    cameraId,
    setCameraId,
    cameraConfig,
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
  } = useLiveAnalytics();

  const [activeTab, setActiveTab] = useState("overview");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [kioskMode, setKioskMode] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [selectedEvent, setSelectedEvent] = useState(null);
  const [seedingDemo, setSeedingDemo] = useState(false);
  const [dismissedAlerts, setDismissedAlerts] = useState(() => new Set());
  const [dismissedToasts, setDismissedToasts] = useState(() => new Set());
  const searchInputRef = useRef(null);

  const activeAlerts = useMemo(() => alertsData?.active_alerts || [], [alertsData]);
  const visibleToasts = useMemo(
    () => activeAlerts.filter((a) => !dismissedToasts.has(a.rule_id)).slice(0, 3),
    [activeAlerts, dismissedToasts]
  );

  // Auto-rotate Overview <-> History every 30s when in TV / Kiosk mode
  useEffect(() => {
    if (!kioskMode) return undefined;
    const timer = setInterval(() => {
      setActiveTab((prev) => (prev === "overview" ? "history" : "overview"));
    }, 30000);
    return () => clearInterval(timer);
  }, [kioskMode]);

  const handleSeedDemo = useCallback(async () => {
    setSeedingDemo(true);
    try {
      await seedDemoEvents({ camera_id: cameraId, count: 48 });
      await refreshAll();
    } finally {
      setSeedingDemo(false);
    }
  }, [cameraId, refreshAll]);

  const handleDownloadReport = useCallback(() => {
    downloadSummaryReport({ cameraId, dateFrom, dateTo, summary, insights });
  }, [cameraId, dateFrom, dateTo, summary, insights]);

  const handlePrintReport = useCallback(() => {
    printSummaryReport({ cameraId, dateFrom, dateTo, summary, insights });
  }, [cameraId, dateFrom, dateTo, summary, insights]);

  // Global keyboard shortcuts (ignored when typing inside inputs/selects/textareas)
  useEffect(() => {
    const onKeyDown = (e) => {
      const tag = e.target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") {
        if (e.key === "Escape") e.target.blur();
        return;
      }

      if (e.key === "?") {
        e.preventDefault();
        setHelpOpen((v) => !v);
      } else if (e.key === "t" || e.key === "T") {
        e.preventDefault();
        toggleTheme();
      } else if (e.key === "k" || e.key === "K") {
        e.preventDefault();
        setKioskMode((v) => !v);
      } else if (e.key === "r" || e.key === "R") {
        e.preventDefault();
        refreshAll();
      } else if (e.key === "f" || e.key === "F") {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("va:toggle-fullscreen"));
      } else if (e.key === "/") {
        e.preventDefault();
        setActiveTab("events");
        setTimeout(() => searchInputRef.current?.focus(), 40);
      } else if (e.key >= "1" && e.key <= "5") {
        const target = NAV_ITEMS[Number(e.key) - 1];
        if (target) setActiveTab(target.id);
      } else if (e.key === "Escape" && kioskMode) {
        setKioskMode(false);
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [kioskMode, refreshAll, toggleTheme]);

  const isSingleScreen = !kioskMode && activeTab === "overview";

  return (
    <div
      className={`app-shell ${kioskMode ? "is-kiosk" : ""} ${
        isSingleScreen ? "is-overview-viewport" : ""
      }`}
    >
      {!kioskMode && (
        <Header
          cameras={cameras}
          cameraId={cameraId}
          onCameraChange={setCameraId}
          transport={transport}
          lastSynced={lastSynced}
          theme={theme}
          onToggleTheme={toggleTheme}
          onRefresh={refreshAll}
          onToggleKiosk={() => setKioskMode((v) => !v)}
          onShowHelp={() => setHelpOpen(true)}
          onDownloadReport={handleDownloadReport}
          onSeedDemo={handleSeedDemo}
          seedingDemo={seedingDemo}
          activeAlertsCount={activeAlerts.length}
          onToggleSidebar={() => setSidebarCollapsed((v) => !v)}
          sidebarCollapsed={sidebarCollapsed}
        />
      )}

      {kioskMode && (
        <div className="kiosk-bar mono">
          <span>
            KIOSK MODE · {cameraId} · VIEW: {activeTab.toUpperCase()} (AUTO-ROTATES 30S)
          </span>
          <button type="button" className="mini-btn" onClick={() => setKioskMode(false)}>
            EXIT KIOSK (K)
          </button>
        </div>
      )}

      <div className={`workspace-body ${sidebarCollapsed || kioskMode ? "rail-collapsed" : ""}`}>
        {!kioskMode && (
          <aside className={`left-rail ${sidebarCollapsed ? "is-collapsed" : ""}`} aria-label="Main navigation">
            <nav className="rail-nav">
              {NAV_ITEMS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`rail-btn ${activeTab === item.id ? "active" : ""}`}
                  onClick={() => setActiveTab(item.id)}
                  title={item.label}
                >
                  <span className="rail-code mono">{item.code}</span>
                  {!sidebarCollapsed && <span className="rail-label">{item.label}</span>}
                </button>
              ))}
            </nav>

            {!sidebarCollapsed && (
              <div className="rail-footer mono">
                <div className="muted">SHORTCUTS</div>
                <div>? HELP · K KIOSK</div>
                <div>T THEME · / SEARCH</div>
              </div>
            )}
          </aside>
        )}

        <main className="main-stage">
          <TickerStrip events={summary.recent_events} />

          {!kioskMode && (
            <AlertsBanner
              alerts={activeAlerts}
              dismissedIds={dismissedAlerts}
              onDismiss={(id) =>
                setDismissedAlerts((prev) => {
                  const next = new Set(prev);
                  next.add(id);
                  return next;
                })
              }
            />
          )}

          {error && (
            <div className="error-banner" role="alert">
              <span className="mono strong">TELEMETRY DISRUPTED: {error}</span>
              <button type="button" className="mini-btn" onClick={refreshAll}>
                RETRY
              </button>
            </div>
          )}

          {activeTab === "overview" && (
            <div className="overview-grid">
              <section className="overview-hero">
                <LiveStreamPlayer streamInfo={streamInfo} compact />
                <TelemetrySummary summary={summary} insights={insights} loading={loading} />
              </section>

              <section className="overview-bottom">
                <ColorDistributionCard summary={summary} loading={loading} compact />
                <VehicleTypeCard summary={summary} loading={loading} compact />
                <EventsLedger
                  cameraId={cameraId}
                  eventsPage={eventsPage}
                  filters={filters}
                  onFilterChange={updateFilters}
                  livePaused={livePaused}
                  onToggleLivePaused={() => setLivePaused((v) => !v)}
                  onSelectSnapshot={setSelectedEvent}
                  flashIds={flashIds}
                  loading={loading}
                  compact
                />
              </section>
            </div>
          )}

          {activeTab === "live" && (
            <div className="live-view-grid">
              <LiveStreamPlayer streamInfo={streamInfo} />
              <TelemetrySummary summary={summary} insights={insights} loading={loading} />
            </div>
          )}

          {activeTab === "history" && (
            <div className="history-view">
              <div className="history-toolbar">
                <span className="mono muted">HISTORICAL ANALYTICS & INSIGHTS ({cameraId})</span>
                <div className="history-actions">
                  <button type="button" className="mini-btn" onClick={handleDownloadReport}>
                    DOWNLOAD REPORT (HTML)
                  </button>
                  <button type="button" className="mini-btn" onClick={handlePrintReport}>
                    PRINT / SAVE PDF
                  </button>
                </div>
              </div>
              <HistoricalFlowCard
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
              <FlowInsightsHeatmapCard insights={insights} />
              <div className="analytics-grid">
                <ColorDistributionCard summary={summary} loading={loading} />
                <VehicleTypeCard summary={summary} loading={loading} />
              </div>
              <SystemHealthPanel health={systemHealth} />
            </div>
          )}

          {activeTab === "events" && (
            <EventsLedger
              cameraId={cameraId}
              eventsPage={eventsPage}
              filters={filters}
              onFilterChange={updateFilters}
              dateFrom={dateFrom}
              dateTo={dateTo}
              onDateFromChange={setDateFrom}
              onDateToChange={setDateTo}
              livePaused={livePaused}
              onToggleLivePaused={() => setLivePaused((v) => !v)}
              onSelectSnapshot={setSelectedEvent}
              flashIds={flashIds}
              loading={loading}
              searchInputRef={searchInputRef}
            />
          )}

          {activeTab === "settings" && (
            <SettingsPanel
              cameraId={cameraId}
              cameras={cameras}
              cameraConfig={cameraConfig}
              alertsData={alertsData}
              systemHealth={systemHealth}
              onSaved={() => {
                refreshMetadata();
                refreshAll();
              }}
            />
          )}
        </main>
      </div>

      {visibleToasts.length > 0 && !kioskMode && (
        <div className="toast-stack" aria-live="polite">
          {visibleToasts.map((t) => (
            <div key={t.rule_id} className={`toast-card toast-${t.severity || "warning"}`}>
              <div className="toast-body">
                <strong className="mono">{t.name}</strong>
                <div>{t.message}</div>
              </div>
              <button
                type="button"
                className="mini-btn"
                onClick={() =>
                  setDismissedToasts((prev) => {
                    const next = new Set(prev);
                    next.add(t.rule_id);
                    return next;
                  })
                }
              >
                X
              </button>
            </div>
          ))}
        </div>
      )}

      <SnapshotModal event={selectedEvent} onClose={() => setSelectedEvent(null)} />
      <ShortcutsModal open={helpOpen} onClose={() => setHelpOpen(false)} />
    </div>
  );
}
