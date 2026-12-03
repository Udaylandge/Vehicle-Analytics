import { useRef } from "react";
import { getEventsExportUrl, getMediaUrl } from "../api/client";
import { CANONICAL_COLORS, VEHICLE_TYPES, getColorHex } from "../utils/colors";
import {
  formatDateTime,
  formatRelativeTime,
  formatTimeShort,
  formatUtcTooltip,
  titleCase,
  toIsoOrUndefined,
} from "../utils/formatters";

export default function EventsLedger({
  cameraId,
  eventsPage,
  filters,
  onFilterChange,
  dateFrom,
  dateTo,
  onDateFromChange,
  onDateToChange,
  livePaused,
  onToggleLivePaused,
  onSelectSnapshot,
  flashIds,
  loading,
  compact = false,
  searchInputRef,
}) {
  const localSearchRef = useRef(null);
  const inputRef = searchInputRef || localSearchRef;
  const rows = eventsPage?.events || [];
  const total = eventsPage?.total || 0;
  const { limit, offset, sort_by: sortBy, sort_dir: sortDir } = filters;
  const pageNum = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));

  const handleSort = (col) => {
    if (sortBy === col) {
      onFilterChange({ sort_dir: sortDir === "desc" ? "asc" : "desc" });
    } else {
      onFilterChange({ sort_by: col, sort_dir: "desc" });
    }
  };

  const sortArrow = (col) => {
    if (sortBy !== col) return "";
    return sortDir === "desc" ? " v" : " ^";
  };

  const exportUrl = getEventsExportUrl({
    camera_id: cameraId,
    search: filters.search || undefined,
    type: filters.type || undefined,
    color: filters.color || undefined,
    direction: filters.direction || undefined,
    sort_by: sortBy,
    sort_dir: sortDir,
    from: toIsoOrUndefined(dateFrom),
    to: toIsoOrUndefined(dateTo),
  });

  return (
    <section
      className={`panel ledger-panel ${compact ? "ledger-panel-compact" : ""}`}
      aria-label="Vehicle crossing ledger"
    >
      <div className="panel-head wrap-head">
        <div className="ledger-title-group">
          <h2>{compact ? "Live Events" : "Crossing Ledger"}</h2>
          <span className="count-tag mono">{total}</span>
        </div>

        <div className="ledger-filters">
          <input
            ref={inputRef}
            type="search"
            className="search-input mono"
            placeholder="Track ID (/)"
            aria-label="Search by track ID"
            value={filters.search}
            onChange={(e) => onFilterChange({ search: e.target.value })}
          />

          <button
            type="button"
            className={`mini-btn ${livePaused ? "btn-active-warn" : ""}`}
            onClick={onToggleLivePaused}
            title="Pause or resume live table auto-refresh"
          >
            {livePaused ? "PAUSED" : "LIVE ON"}
          </button>

          {!compact && (
            <>
              <select
                aria-label="Filter by vehicle type"
                value={filters.type}
                onChange={(e) => onFilterChange({ type: e.target.value })}
              >
                <option value="">All Types</option>
                {VEHICLE_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {titleCase(t)}
                  </option>
                ))}
              </select>

              <select
                aria-label="Filter by vehicle color"
                value={filters.color}
                onChange={(e) => onFilterChange({ color: e.target.value })}
              >
                <option value="">All Colors</option>
                {CANONICAL_COLORS.map((c) => (
                  <option key={c} value={c}>
                    {titleCase(c)}
                  </option>
                ))}
              </select>

              <select
                aria-label="Filter by direction"
                value={filters.direction}
                onChange={(e) => onFilterChange({ direction: e.target.value })}
              >
                <option value="">All Directions</option>
                <option value="in">Inbound (IN)</option>
                <option value="out">Outbound (OUT)</option>
                <option value="unknown">Unknown</option>
              </select>

              {onDateFromChange && (
                <input
                  type="datetime-local"
                  className="compact-date-input mono"
                  value={dateFrom}
                  onChange={(e) => onDateFromChange(e.target.value)}
                  aria-label="Filter start time"
                />
              )}
              {onDateToChange && (
                <input
                  type="datetime-local"
                  className="compact-date-input mono"
                  value={dateTo}
                  onChange={(e) => onDateToChange(e.target.value)}
                  aria-label="Filter end time"
                />
              )}

              <a className="mini-btn csv-link" href={exportUrl} download="vehicle_events.csv">
                EXPORT CSV
              </a>
            </>
          )}
        </div>
      </div>

      <div className="ledger-scroll">
        <table className="ledger-table">
          <thead>
            <tr>
              <th>SNAP</th>
              {!compact && (
                <th className="sortable" onClick={() => handleSort("id")}>
                  EVENT{sortArrow("id")}
                </th>
              )}
              <th className="sortable" onClick={() => handleSort("track_id")}>
                TRACK{sortArrow("track_id")}
              </th>
              <th className="sortable" onClick={() => handleSort("vehicle_type")}>
                TYPE{sortArrow("vehicle_type")}
              </th>
              <th className="sortable" onClick={() => handleSort("color")}>
                COLOR{sortArrow("color")}
              </th>
              <th className="sortable" onClick={() => handleSort("direction")}>
                DIR{sortArrow("direction")}
              </th>
              {!compact && (
                <th className="sortable" onClick={() => handleSort("confidence")}>
                  CONF{sortArrow("confidence")}
                </th>
              )}
              {!compact && (
                <th className="sortable" onClick={() => handleSort("speed_kmh")}>
                  SPEED (EST){sortArrow("speed_kmh")}
                </th>
              )}
              <th className="sortable" onClick={() => handleSort("event_time")}>
                TIME (LOCAL){sortArrow("event_time")}
              </th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              Array.from({ length: compact ? 4 : 6 }).map((_, idx) => (
                <tr key={idx}>
                  <td colSpan={compact ? 6 : 9}>
                    <div className="skeleton skeleton-row" />
                  </td>
                </tr>
              ))
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={compact ? 6 : 9} className="ledger-empty mono">
                  NO MATCHING CROSSINGS FOUND
                </td>
              </tr>
            ) : (
              rows.map((ev) => {
                const isFlashing = flashIds?.has(ev.id);
                const dir = String(ev.direction || "unknown").toLowerCase();
                const snapSrc = ev.snapshot_url ? getMediaUrl(ev.snapshot_url) : "";
                return (
                  <tr key={ev.id} className={isFlashing ? "row-flash" : ""}>
                    <td>
                      {snapSrc ? (
                        <button
                          type="button"
                          className="snap-thumb-btn"
                          onClick={() => onSelectSnapshot?.(ev)}
                          title="Click to enlarge vehicle snapshot"
                        >
                          <img
                            src={snapSrc}
                            alt={`Vehicle ${ev.track_id}`}
                            className="snap-thumb"
                          />
                        </button>
                      ) : (
                        <span className="snap-placeholder mono">-</span>
                      )}
                    </td>
                    {!compact && <td className="mono strong">#{ev.id}</td>}
                    <td className="mono">#{ev.track_id}</td>
                    <td>
                      <span className="type-badge">{titleCase(ev.vehicle_type)}</span>
                    </td>
                    <td>
                      <span className="color-cell">
                        <span
                          className="color-chip"
                          style={{ backgroundColor: getColorHex(ev.color) }}
                          aria-hidden="true"
                        />
                        {titleCase(ev.color)}
                      </span>
                    </td>
                    <td>
                      <span className={`dir-badge dir-${dir}`}>
                        {dir === "in" ? "IN" : dir === "out" ? "OUT" : "UNK"}
                      </span>
                    </td>
                    {!compact && (
                      <td className="mono muted">
                        {ev.confidence != null ? `${Math.round(ev.confidence * 100)}%` : "-"}
                      </td>
                    )}
                    {!compact && (
                      <td className="mono">
                        {ev.speed_kmh != null ? `~${ev.speed_kmh} km/h` : "-"}
                      </td>
                    )}
                    <td className="mono" title={formatUtcTooltip(ev.event_time)}>
                      <span>{compact ? formatTimeShort(ev.event_time) : formatDateTime(ev.event_time)}</span>
                      <span className="rel-time muted"> ({formatRelativeTime(ev.event_time)})</span>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {!compact && (
        <div className="ledger-footer">
          <span className="mono muted">
            PAGE {pageNum} OF {totalPages}
          </span>
          <div className="pager-btns">
            <button
              type="button"
              className="mini-btn"
              disabled={offset === 0}
              onClick={() => onFilterChange({ offset: Math.max(0, offset - limit) })}
            >
              PREV
            </button>
            <button
              type="button"
              className="mini-btn"
              disabled={offset + limit >= total}
              onClick={() => onFilterChange({ offset: offset + limit })}
            >
              NEXT
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
