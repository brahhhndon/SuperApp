import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { BREAKPOINTS, useMediaQuery } from './breakpoints.js';
import { registerArrange, useShellArrangeHost } from './arrangeRegistry.js';
import { viewerStorage } from './viewer.js';

/**
 * A screen's panels, arranged by the reader, on a computer.
 *
 * Below `BOARD_MIN` a screen keeps its own layout untouched — the phone is
 * where the trip and Date Night are used on the move, and nothing here may
 * change it. At or above it, the screen hands its panels to a Board: a
 * twelve-column grid in which each panel can be dragged into place (or moved
 * with buttons, for a keyboard), sized to a third, a half, two-thirds or the
 * full width, hidden and brought back. The arrangement is kept on this device
 * (localStorage, like the display settings) — a laptop and a monitor want
 * different ones — and a panel added in code later joins at the end rather
 * than being lost to an old saved order.
 *
 * `pack` closes the gaps a row-aligned grid leaves beside a tall panel (the
 * owner, 2026-11-11: "empty space on the right"): the grid counts in 1px rows
 * and each panel spans as many as it is tall, so the next panel rises into the
 * column that ends first, as a masonry does. Only where asked: Date Night's
 * panels are meant to sit in rows.
 *
 * Panels that render nothing are not shown (`:has` in shell.css), so a quiet
 * day does not leave empty boxes; in Arrange mode every panel shows, so a
 * panel can be placed before it has something to say.
 */
// Boards start at the Large size class (DESIGN.md §3); it was 1100px before
// the four classes existed.
export const BOARD_MIN = BREAKPOINTS.large;

export const SIZES = [
  { id: 'third', cols: 4, label: '⅓', name: 'a third' },
  { id: 'half', cols: 6, label: '½', name: 'half' },
  { id: 'two-thirds', cols: 8, label: '⅔', name: 'two-thirds' },
  { id: 'full', cols: 12, label: 'Full', name: 'the full width' },
];
const COLS = Object.fromEntries(SIZES.map((s) => [s.id, s.cols]));

/** True on a screen wide enough for a board. False wherever it can't be asked. */
export function useWideScreen(min = BOARD_MIN) {
  return useMediaQuery(`(width >= ${min}px)`);
}

const keyOf = (id) => `super-app:board:${id}`;

export function readLayout(id, storage) {
  try {
    const parsed = JSON.parse((storage ?? viewerStorage())?.getItem(keyOf(id)) || 'null');
    if (parsed && typeof parsed === 'object') {
      return {
        order: Array.isArray(parsed.order) ? parsed.order.filter((x) => typeof x === 'string') : [],
        sizes: parsed.sizes && typeof parsed.sizes === 'object' ? parsed.sizes : {},
        hidden: Array.isArray(parsed.hidden) ? parsed.hidden.filter((x) => typeof x === 'string') : [],
      };
    }
  } catch { /* unreadable is the same as never arranged */ }
  return { order: [], sizes: {}, hidden: [] };
}

function writeLayout(id, layout, storage) {
  try {
    const store = storage ?? viewerStorage();
    if (!layout.order.length && !Object.keys(layout.sizes).length && !layout.hidden.length) store?.removeItem(keyOf(id));
    else store?.setItem(keyOf(id), JSON.stringify(layout));
  } catch { /* an arrangement that cannot be saved still applies this visit */ }
}

/** The panels in the saved order, any the save does not know appended in code order. */
export function arrange(panels, layout) {
  const known = new Set(panels.map((p) => p.id));
  const saved = layout.order.filter((id) => known.has(id));
  const rest = panels.map((p) => p.id).filter((id) => !saved.includes(id));
  const byId = Object.fromEntries(panels.map((p) => [p.id, p]));
  return [...saved, ...rest].map((id) => byId[id]);
}

/** `id` placed just before (or after) `target`; hidden panels keep their places. */
export function placed(list, id, target, after = false) {
  if (!list.includes(id) || !list.includes(target) || id === target) return list;
  const next = list.filter((x) => x !== id);
  next.splice(next.indexOf(target) + (after ? 1 : 0), 0, id);
  return next;
}

// The grid's row when packing: a unit to measure in, not a size anything is drawn at.
const ROW_UNIT = '1px';

export default function Board({ id, label, panels, storage, pack = false }) {
  const gridRef = useRef(null);
  const [layout, setLayout] = useState(() => readLayout(id, storage));
  const [arranging, setArranging] = useState(false);
  const [dragging, setDragging] = useState(null);
  const hosted = useShellArrangeHost();

  const ordered = useMemo(() => arrange(panels, layout), [panels, layout]);
  const visible = ordered.filter((p) => !layout.hidden.includes(p.id));
  const hidden = ordered.filter((p) => layout.hidden.includes(p.id));
  const hiddenCount = hidden.length;

  useEffect(() => {
    if (!hosted) return undefined;
    return registerArrange({
      id: `board:${id}`,
      title: label ? `Arrange ${label}` : 'Arrange panels',
      hidden: hiddenCount,
      active: arranging,
      open: () => setArranging((v) => !v),
    });
  }, [hosted, id, label, hiddenCount, arranging]);

  const update = (change) => {
    setLayout((prev) => {
      const next = change({ ...prev, order: arrange(panels, prev).map((p) => p.id) });
      writeLayout(id, next, storage);
      return next;
    });
  };
  // Packing: each panel spans the rows its height (and the gap under it) comes to, kept as it grows.
  const shown = visible.map((p) => p.id).join('|');
  useLayoutEffect(() => {
    const grid = gridRef.current;
    if (!pack || !grid || typeof ResizeObserver === 'undefined') return undefined;
    const fit = (cell) => {
      const gap = parseFloat(getComputedStyle(grid).columnGap) || 0;
      cell.style.gridRowEnd = `span ${Math.max(1, Math.ceil(cell.getBoundingClientRect().height + gap))}`;
    };
    const watcher = new ResizeObserver((entries) => entries.forEach((e) => fit(e.target)));
    grid.querySelectorAll(':scope > .board-cell').forEach((cell) => { fit(cell); watcher.observe(cell); });
    return () => watcher.disconnect();
  }, [pack, shown, arranging]);
  const sizeOf = (panel) => layout.sizes[panel.id] || panel.size || 'third';
  const place = (panelId, target, after) => update((l) => ({ ...l, order: placed(l.order, panelId, target, after) }));

  return (
    <div className={`board${arranging ? ' is-arranging' : ''}`} aria-label={label}>
      {(!hosted || arranging) && (
        <div className="board-bar">
          <button type="button" className="btn" aria-pressed={arranging} onClick={() => setArranging((v) => !v)}>
            {arranging ? 'Done' : 'Arrange'}
          </button>
          {arranging && (
            <>
              <span className="board-hint">Drag a panel by its bar, or use its buttons. Kept on this device.</span>
              {hidden.map((p) => (
                <button key={p.id} type="button" className="btn"
                  onClick={() => update((l) => ({ ...l, hidden: l.hidden.filter((h) => h !== p.id) }))}>
                  + {p.title}
                </button>
              ))}
              <button type="button" className="btn btn-ghost"
                onClick={() => update(() => ({ order: [], sizes: {}, hidden: [] }))}>
                Reset
              </button>
            </>
          )}
        </div>
      )}
      <div className={`board-grid${pack ? ' is-packed' : ''}`} ref={gridRef}
        style={pack ? { gridAutoRows: ROW_UNIT, rowGap: 0 } : undefined}>
        {visible.map((panel) => {
          const size = sizeOf(panel);
          const at = visible.indexOf(panel);
          const before = visible[at - 1];
          const after = visible[at + 1];
          return (
            <section
              key={panel.id}
              className={`board-cell${panel.sticky ? ' is-sticky' : ''}${dragging === panel.id ? ' is-dragging' : ''}`}
              style={{ gridColumn: `span ${COLS[size] || 4}` }}
              aria-label={panel.title}
              data-panel={panel.id}
              onDragOver={arranging ? (event) => { event.preventDefault(); } : undefined}
              onDrop={arranging ? (event) => {
                event.preventDefault();
                const from = event.dataTransfer?.getData('text/plain') || dragging;
                if (from && from !== panel.id) place(from, panel.id, false);
                setDragging(null);
              } : undefined}
            >
              {arranging && (
                <div
                  className="board-cell-bar"
                  draggable
                  onDragStart={(event) => {
                    event.dataTransfer?.setData('text/plain', panel.id);
                    setDragging(panel.id);
                  }}
                  onDragEnd={() => setDragging(null)}
                >
                  <span className="board-grip" aria-hidden="true">⠿</span>
                  <span className="board-cell-title">{panel.title}</span>
                  <span className="board-sizes" role="radiogroup" aria-label={`Width of ${panel.title}`}>
                    {SIZES.map((s) => (
                      <button key={s.id} type="button" role="radio" aria-checked={size === s.id}
                        aria-label={`${panel.title}: ${s.name}`}
                        className={`board-size${size === s.id ? ' is-on' : ''}`}
                        onClick={() => update((l) => ({ ...l, sizes: { ...l.sizes, [panel.id]: s.id } }))}>
                        {s.label}
                      </button>
                    ))}
                  </span>
                  <button type="button" className="board-size" aria-label={`Move ${panel.title} earlier`}
                    disabled={!before} onClick={() => place(panel.id, before.id, false)}>←</button>
                  <button type="button" className="board-size" aria-label={`Move ${panel.title} later`}
                    disabled={!after} onClick={() => place(panel.id, after.id, true)}>→</button>
                  <button type="button" className="board-size" aria-label={`Hide ${panel.title}`}
                    onClick={() => update((l) => ({ ...l, hidden: [...l.hidden, panel.id] }))}>×</button>
                </div>
              )}
              <div className="board-cell-body">{panel.node}</div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
