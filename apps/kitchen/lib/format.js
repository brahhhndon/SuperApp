export function fmtTime(m) {
  if (m == null || m === '') return '—';
  m = +m;
  if (m < 60) return m + 'm';
  const h = Math.floor(m / 60), rem = m % 60;
  return rem ? `${h}h ${rem}m` : `${h}h`;
}
