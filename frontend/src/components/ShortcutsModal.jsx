import { useEffect } from "react";

const SHORTCUTS = [
  { key: "T", desc: "Toggle Day / Night Shift theme" },
  { key: "K", desc: "Toggle TV / Kiosk mode (auto-rotates Overview & History every 30s)" },
  { key: "R", desc: "Refresh telemetry & analytics now" },
  { key: "F", desc: "Toggle fullscreen live video" },
  { key: "/", desc: "Focus events table Track ID search" },
  { key: "1 - 5", desc: "Switch views (Overview, Live, History, Events, Settings)" },
  { key: "?", desc: "Show or hide this keyboard shortcuts guide" },
];

export default function ShortcutsModal({ open, onClose }) {
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts" onClick={onClose}>
      <div className="modal-card modal-narrow" onClick={(e) => e.stopPropagation()}>
        <div className="panel-head">
          <h2>Keyboard Shortcuts</h2>
          <button type="button" className="mini-btn" onClick={onClose}>
            CLOSE
          </button>
        </div>
        <div className="shortcuts-list">
          {SHORTCUTS.map((s) => (
            <div key={s.key} className="shortcut-row">
              <kbd className="shortcut-kbd mono">{s.key}</kbd>
              <span>{s.desc}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
