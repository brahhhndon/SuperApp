/**
 * Move one row up or down.
 *
 * Buttons rather than drag-and-drop, because the phone browser is a
 * first-class target here and dragging a list item on a touch screen fights
 * the scroll gesture it is indistinguishable from. Two taps that always work
 * beat one gesture that works on a desktop.
 *
 * The ends are disabled rather than hidden: a control that vanishes at the
 * boundary makes the row jump under your thumb as the button you were aiming
 * at stops existing.
 */
export default function Reorder({ index, count, onMove, busy, what = 'row' }) {
  if (count < 2) return null;
  return (
    <span className="career-reorder">
      <button
        type="button"
        className="btn career-move"
        disabled={busy || index === 0}
        aria-label={`Move this ${what} up`}
        onClick={() => onMove(index, index - 1)}
      >
        ↑
      </button>
      <button
        type="button"
        className="btn career-move"
        disabled={busy || index === count - 1}
        aria-label={`Move this ${what} down`}
        onClick={() => onMove(index, index + 1)}
      >
        ↓
      </button>
    </span>
  );
}

/** A copy of `list` with the item at `from` moved to `to`. */
export function moved(list, from, to) {
  const out = list.slice();
  const [item] = out.splice(from, 1);
  out.splice(to, 0, item);
  return out;
}
