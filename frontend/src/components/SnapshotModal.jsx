import { useEffect } from "react";
import { getMediaUrl } from "../api/client";
import { formatDateTime, formatUtcTooltip, titleCase } from "../utils/formatters";

export default function SnapshotModal({ event, onClose }) {
  useEffect(() => {
    if (!event) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [event, onClose]);

  if (!event) return null;
  const imgUrl = getMediaUrl(event.snapshot_url);

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Vehicle snapshot preview" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="panel-head">
          <h2>
            Track #{event.track_id} - {titleCase(event.vehicle_type)}
          </h2>
          <button type="button" className="mini-btn" onClick={onClose}>
            CLOSE
          </button>
        </div>

        <div className="snapshot-modal-body">
          {imgUrl ? (
            <img src={imgUrl} alt={`Snapshot for track ${event.track_id}`} className="snapshot-large" />
          ) : (
            <div className="empty-box mono">NO SNAPSHOT AVAILABLE</div>
          )}

          <div className="snapshot-meta mono">
            <div>CAMERA: {event.camera_id}</div>
            <div>COLOR: {titleCase(event.color)}</div>
            <div>DIRECTION: {String(event.direction).toUpperCase()}</div>
            {event.confidence != null && <div>CONFIDENCE: {Math.round(event.confidence * 100)}%</div>}
            {event.speed_kmh != null && <div>SPEED (EST): ~{event.speed_kmh} km/h</div>}
            <div title={formatUtcTooltip(event.event_time)}>
              TIME: {formatDateTime(event.event_time)}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
