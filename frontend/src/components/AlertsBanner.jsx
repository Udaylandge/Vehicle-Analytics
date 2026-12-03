export default function AlertsBanner({ alerts, dismissedIds, onDismiss }) {
  const visible = (alerts || []).filter((a) => !dismissedIds?.has(a.rule_id));
  if (visible.length === 0) return null;

  return (
    <div className="alerts-stack" role="status" aria-live="polite">
      {visible.map((alert) => (
        <div key={alert.rule_id} className={`alert-banner alert-${alert.severity || "warning"}`}>
          <div className="alert-banner-text">
            <span className="mono strong">[{String(alert.severity || "ALERT").toUpperCase()}]</span>
            <span>{alert.name}:</span>
            <span>{alert.message}</span>
          </div>
          <button
            type="button"
            className="mini-btn"
            onClick={() => onDismiss?.(alert.rule_id)}
            aria-label="Dismiss alert"
          >
            DISMISS
          </button>
        </div>
      ))}
    </div>
  );
}
