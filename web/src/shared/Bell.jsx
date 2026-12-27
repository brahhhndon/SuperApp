import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import Icon from './Icon.jsx';
import NeedsActions from './NeedsActions.jsx';
import { refreshAttention, useAttention } from './store/attention.js';
import { twelveHour } from './time.js';

/**
 * Needs-you in the frame (phase 2.7; docs/specs/needs-you.md): the bell in
 * the top bar on every screen, and the Now banner above the page.
 *
 * The bell counts Now and Today; FYI waits in the list without a number. Each
 * item offers its actions — go somewhere, or settle it here — and leaves the
 * list when what it was about is resolved.
 */

// The list loads the first time the bell opens (or as the finger lands):
// every screen draws the bell, few open it.
const loadNeedsList = () => import('./NeedsList.jsx');
const NeedsList = lazy(loadNeedsList);

/** The bell in words. "Nothing" only once the server has answered. */
function bellWords({ counts, loaded, failed }) {
  const count = counts.now + counts.today;
  if (count) return `Needs you: ${count} ${count === 1 ? 'thing' : 'things'}`;
  if (counts.fyi) return `Needs you: nothing now, ${counts.fyi} to look at`;
  if (loaded) return 'Needs you: nothing';
  return failed ? 'Needs you: could not check' : 'Needs you: checking';
}

export default function Bell() {
  const attention = useAttention();
  const { items, counts, loaded, failed } = attention;
  const [open, setOpen] = useState(false);
  const wrapRef = useRef(null);
  const buttonRef = useRef(null);
  const count = counts.now + counts.today;
  const location = useLocation();
  const navigate = useNavigate();

  // A tapped push (server/needs_push.py) arrives with `needs=1`: the bell
  // opens over the item's own screen, its buttons one tap away, and the
  // address drops the flag so a reload or Back doesn't open it again.
  const pushed = new URLSearchParams(location.search).has('needs');
  if (pushed && !open) setOpen(true);
  useEffect(() => {
    if (!pushed) return;
    loadNeedsList();
    const params = new URLSearchParams(location.search);
    params.delete('needs');
    const search = params.toString();
    navigate({ pathname: location.pathname, search: search ? `?${search}` : '', hash: location.hash },
      { replace: true, state: location.state });
  }, [pushed, location, navigate]);

  // Opened before the first read, which waits for the screen to draw: ask now.
  useEffect(() => { if (open && !loaded) refreshAttention(); }, [open, loaded]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => {
      if (event.key === 'Escape') {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    const onPointer = (event) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target)) setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onPointer);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onPointer);
    };
  }, [open]);

  return (
    <div className="shell-display shell-needs" ref={wrapRef}>
      <button ref={buttonRef} type="button" className={`shell-settings${open ? ' is-active' : ''}`}
        aria-expanded={open} aria-controls="shell-needs-panel" onClick={() => setOpen((v) => !v)}
        onPointerDown={loadNeedsList} onFocus={loadNeedsList}
        aria-label={bellWords(attention)}
        title="What needs you">
        <Icon name="bell" />
        <span className="shell-settings-name">Needs you</span>
        {count > 0 && <span className={`shell-needs-count${counts.now ? ' is-now' : ''}`} aria-hidden="true">{count}</span>}
      </button>
      {open && (
        <div className="shell-display-panel shell-needs-panel" id="shell-needs-panel" role="group" aria-label="Needs you">
          <Suspense fallback={null}><NeedsList items={items} loaded={loaded} failed={failed} onDone={() => setOpen(false)} /></Suspense>
        </div>
      )}
    </div>
  );
}

/** The first Now item, above the page on every screen, with its first action. */
export function NowBannerView({ item, more = 0 }) {
  if (!item) return null;
  return (
    <div className="shell-banner shell-now" role="status">
      <span><strong>{twelveHour(item.title)}</strong>{item.detail ? ` — ${twelveHour(item.detail)}` : ''}{more > 0 ? ` (and ${more} more)` : ''}</span>
      <NeedsActions item={{ ...item, actions: item.actions?.slice(0, 1) }} />
    </div>
  );
}

export function NowBanner() {
  const { items } = useAttention();
  const now = items.filter((i) => i.level === 'now');
  return <NowBannerView item={now[0]} more={now.length - 1} />;
}
