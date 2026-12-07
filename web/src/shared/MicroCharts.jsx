import './micro-charts.css';

const RING_R = 9;
const RING_CIRCUMFERENCE = Number((2 * Math.PI * RING_R).toFixed(2));

function pointValue(entry) {
  if (typeof entry === 'number') return Number.isFinite(entry) ? entry : null;
  if (entry && typeof entry === 'object') {
    const raw = entry.balance ?? entry.amount ?? entry.value ?? entry.total ?? entry.spend;
    const n = Number(raw);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

/**
 * Balance-to-payday sparkline (`viewBox="0 0 120 28"`).
 * Renders nothing when fewer than 2 real points exist.
 * When `hidden` is true (`useMoneyHidden()`), renders a flat placeholder bar
 * with `data-hidden="true"` and reveals zero numbers or path geometry.
 */
export function SpendSparkline({ points = [], hidden = false, label = 'Balance to payday' }) {
  const values = (Array.isArray(points) ? points : [])
    .map(pointValue)
    .filter((v) => v !== null);

  if (values.length < 2) return null;

  if (hidden) {
    return (
      <span className="micro-spark is-hidden" data-hidden="true">
        <span className="micro-spark-mask" aria-hidden="true" />
        <span className="micro-spark-label">Hidden</span>
      </span>
    );
  }

  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min;
  const minIdx = values.indexOf(min);
  const coords = values.map((v, idx) => {
    const x = 4 + (idx / (values.length - 1)) * 112;
    const y = span === 0 ? 14 : 24 - ((v - min) / span) * 20;
    return [Number(x.toFixed(1)), Number(y.toFixed(1))];
  });
  const d = coords.map(([x, y], i) => `${i === 0 ? 'M' : 'L'} ${x} ${y}`).join(' ');
  const [endX, endY] = coords[coords.length - 1];
  const [lowX, lowY] = coords[minIdx];

  return (
    <span className="micro-spark">
      <svg
        className="micro-spark-svg"
        viewBox="0 0 120 28"
        width="120"
        height="28"
        aria-hidden="true"
        focusable="false"
      >
        <path className="micro-spark-line" d={d} />
        {span > 0 && minIdx < coords.length - 1 && (
          <circle className="micro-spark-low" cx={lowX} cy={lowY} r="2.25" />
        )}
        <circle className="micro-spark-dot" cx={endX} cy={endY} r="2.75" />
      </svg>
      <span className="micro-spark-label">{label}</span>
    </span>
  );
}

/**
 * Compact 24x24 circular progress ring for pantry ingredient coverage.
 */
export function PantryRing({ matched = 0, total = 0, label }) {
  const safeTotal = Math.max(0, Number(total) || 0);
  const safeMatched = Math.max(0, Math.min(safeTotal, Number(matched) || 0));
  const pct = safeTotal > 0 ? Math.round((safeMatched / safeTotal) * 100) : 0;
  const offset = Number((RING_CIRCUMFERENCE * (1 - pct / 100)).toFixed(2));

  return (
    <span className="micro-ring">
      <svg
        className="micro-ring-svg"
        viewBox="0 0 24 24"
        width="24"
        height="24"
        aria-hidden="true"
        focusable="false"
      >
        <circle className="micro-ring-track" cx="12" cy="12" r={RING_R} />
        <circle
          className="micro-ring-fill"
          cx="12"
          cy="12"
          r={RING_R}
          strokeDasharray={RING_CIRCUMFERENCE}
          strokeDashoffset={offset}
          transform="rotate(-90 12 12)"
        />
      </svg>
      <span className="micro-ring-pct">{pct}%</span>
      {label && <span className="micro-ring-label">{label}</span>}
    </span>
  );
}

/**
 * Compact horizontal pill bar for low/high temperatures with tabular figures.
 */
export function TempRangeBar({ low, high, unit = '°', label }) {
  const lo = low != null && Number.isFinite(Number(low)) ? Math.round(Number(low)) : null;
  const hi = high != null && Number.isFinite(Number(high)) ? Math.round(Number(high)) : null;
  const isCelsius = typeof unit === 'string' && unit.toLowerCase().includes('c');
  const minScale = isCelsius ? -10 : 10;
  const maxScale = isCelsius ? 40 : 100;
  const clamp = (v) => Math.max(0, Math.min(1, (v - minScale) / (maxScale - minScale)));

  const start = lo !== null ? clamp(lo) : 0.2;
  const end = hi !== null ? Math.max(start + 0.14, clamp(hi)) : Math.min(1, start + 0.35);
  const barX = Math.round(start * 64);
  const barW = Math.max(8, Math.round((Math.min(1, end) - start) * 64));

  return (
    <span className="micro-temp">
      {label && <span className="micro-temp-label">{label}</span>}
      <span className="micro-temp-num is-low">{lo !== null ? `${lo}${unit}` : '—'}</span>
      <svg
        className="micro-temp-svg"
        viewBox="0 0 64 8"
        width="64"
        height="8"
        aria-hidden="true"
        focusable="false"
      >
        <rect className="micro-temp-track" x="0" y="1" width="64" height="6" rx="3" />
        <rect className="micro-temp-fill" x={barX} y="1" width={barW} height="6" rx="3" />
      </svg>
      <span className="micro-temp-num is-high">{hi !== null ? `${hi}${unit}` : '—'}</span>
    </span>
  );
}
