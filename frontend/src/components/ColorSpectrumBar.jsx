import { getColorHex } from "../utils/colors";
import { titleCase } from "../utils/formatters";

export default function ColorSpectrumBar({ byColor, total }) {
  const items = byColor || [];
  const denom = total > 0 ? total : items.reduce((acc, row) => acc + row.count, 0);

  return (
    <div className="spectrum-box">
      <div className="spectrum-header">
        <span className="tile-label">COLOR SPECTRUM</span>
        <span className="mono muted">{items.length} SHADES</span>
      </div>

      {denom === 0 || items.length === 0 ? (
        <div className="spectrum-empty mono">NO COLOR DATA YET</div>
      ) : (
        <>
          <div className="spectrum-bar" role="img" aria-label="Proportional color distribution">
            {items.map((item) => {
              const pct = Math.max((item.count / denom) * 100, 3);
              return (
                <div
                  key={item.color}
                  className="spectrum-segment"
                  style={{
                    width: `${pct}%`,
                    backgroundColor: getColorHex(item.color),
                  }}
                  title={`${titleCase(item.color)}: ${item.count} (${Math.round((item.count / denom) * 100)}%)`}
                />
              );
            })}
          </div>
          <div className="spectrum-legend">
            {items.slice(0, 6).map((item) => (
              <span key={item.color} className="legend-chip">
                <span
                  className="legend-swatch"
                  style={{ backgroundColor: getColorHex(item.color) }}
                  aria-hidden="true"
                />
                <span>{titleCase(item.color)}</span>
                <span className="mono">{item.count}</span>
              </span>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
