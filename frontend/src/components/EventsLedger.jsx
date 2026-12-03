import { CANONICAL_COLORS, VEHICLE_TYPES, getColorHex } from "../utils/colors";
import { formatDateTime, titleCase } from "../utils/formatters";

export default function EventsLedger({
  eventsPage,
  filters,
  onFilterChange,
  flashIds,
  loading,
}) {
  const rows = eventsPage?.events || [];
  const total = eventsPage?.total || 0;
  const { limit, offset } = filters;
  const pageNum = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));

  return (
    <section className="panel ledger-panel" aria-label="Vehicle crossing ledger">
      <div className="panel-head wrap-head">
        <div className="ledger-title-group">
          <h2>Crossing Ledger</h2>
          <span className="count-tag mono">{total} RECORDS</span>
        </div>

        <div className="ledger-filters">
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
        </div>
      </div>

      <div className="ledger-scroll">
        <table className="ledger-table">
          <thead>
            <tr>
              <th>EVENT</th>
              <th>CAMERA</th>
              <th>TRACK ID</th>
              <th>TYPE</th>
              <th>COLOR</th>
              <th>DIR</th>
              <th>CONF</th>
              <th>TIMESTAMP (LOCAL)</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              Array.from({ length: 5 }).map((_, idx) => (
                <tr key={idx}>
                  <td colSpan={8}>
                    <div className="skeleton skeleton-row" />
                  </td>
                </tr>
              ))
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={8} className="ledger-empty mono">
                  NO MATCHING CROSSINGS FOUND
                </td>
              </tr>
            ) : (
              rows.map((ev) => {
                const isFlashing = flashIds?.has(ev.id);
                const dir = String(ev.direction || "unknown").toLowerCase();
                return (
                  <tr key={ev.id} className={isFlashing ? "row-flash" : ""}>
                    <td className="mono strong">#{ev.id}</td>
                    <td className="mono">{ev.camera_id}</td>
                    <td className="mono">TRK-{ev.track_id}</td>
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
                        {dir === "in" ? "↓ IN" : dir === "out" ? "↑ OUT" : "— UNK"}
                      </span>
                    </td>
                    <td className="mono muted">
                      {ev.confidence != null ? `${Math.round(ev.confidence * 100)}%` : "—"}
                    </td>
                    <td className="mono">{formatDateTime(ev.event_time)}</td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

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
    </section>
  );
}
