import { atLeast, useMediaQuery } from './breakpoints.js';
import './list-detail.css';

/**
 * Shared ListDetail (docs/DESIGN.md §6):
 * - At `--large` (1200px) and up, renders the list beside a sticky elevated
 *   detail inspector (`--surface-raised`, `--edge-sheen`).
 * - Below `--large`, renders only the list so the section opens detail in its
 *   mobile `Sheet` or pushed screen.
 *
 * Pass `split` explicitly only in tests or `/__states` previews.
 */
export function useListDetailSplit() {
  return useMediaQuery(atLeast('large'));
}

export default function ListDetail({
  list,
  detail,
  hasDetail = false,
  empty = null,
  detailLabel = 'Details',
  split,
  className = '',
}) {
  const wide = useListDetailSplit();
  const isSplit = split ?? wide;
  return (
    <div className={`ld-root${isSplit ? ' is-split' : ''}${className ? ` ${className}` : ''}`}>
      <div className="ld-list">{list}</div>
      {isSplit && (
        <aside className="ld-detail" aria-label={detailLabel}>
          {hasDetail
            ? detail
            : (empty ?? <p className="ld-empty">Select an item to see its details.</p>)}
        </aside>
      )}
    </div>
  );
}
