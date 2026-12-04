/**
 * Shared chart chrome. Colors come from CSS custom properties (light/dark are
 * selected separately in styles.css, validated with the dataviz palette check):
 *   --series-principal  slot 1 (blue)
 *   --series-interest   slot 2 (orange)
 * Text never wears a series color; the swatch next to it carries identity.
 */

export const AXIS = { stroke: 'var(--viz-axis)', fontSize: 12, tickLine: false };
export const TICK = { fill: 'var(--text-secondary)', fontSize: 12 };
export const GRID = { stroke: 'var(--viz-grid)', strokeDasharray: '0', vertical: false };

export function Legend({ items }) {
  return (
    <ul className="legend" aria-label="Legend">
      {items.map((it) => (
        <li key={it.label}>
          <span className="legend__swatch" style={{ background: it.color }} aria-hidden="true" />
          {it.label}
        </li>
      ))}
    </ul>
  );
}

export function TooltipBox({ active, payload, label, labelFormatter, valueFormatter }) {
  if (!active || !payload || !payload.length) return null;
  return (
    <div className="viz-tooltip">
      <div className="viz-tooltip__title">{labelFormatter ? labelFormatter(label, payload) : label}</div>
      {payload.map((p) => (
        <div key={p.dataKey} className="viz-tooltip__row">
          <span className="legend__swatch" style={{ background: p.color || p.payload?.fill }} aria-hidden="true" />
          <span>{p.name}</span>
          <strong>{valueFormatter ? valueFormatter(p.value, p) : p.value}</strong>
        </div>
      ))}
    </div>
  );
}

export function ChartCard({ title, subtitle, legend, children, footer }) {
  return (
    <figure className="card chart-card">
      <figcaption className="chart-card__head">
        <div>
          <div className="chart-card__title">{title}</div>
          {subtitle && <div className="muted small">{subtitle}</div>}
        </div>
        {legend}
      </figcaption>
      <div className="chart-card__body">{children}</div>
      {footer}
    </figure>
  );
}
