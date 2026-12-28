import { useCallback, useEffect, useRef, useState } from 'react';
import { useBackOnline } from '../../shared/store/status.js';
import { career } from '../../shared/api.js';
import SectionTabs, { useHashTab } from '../../shared/SectionTabs.jsx';
import { tabsOf } from '../../shared/sections.js';
import PullToRefresh from '../../shared/PullToRefresh.jsx';
import Identity from './components/Identity.jsx';
import History from './components/History.jsx';
import Talks from './components/Talks.jsx';
import Tailor from './components/Tailor.jsx';
import Coach from './components/Coach.jsx';
import Compare from './components/Compare.jsx';
import { viewerStorage } from '../../shared/viewer.js';

/**
 * The career section: the ground truth a résumé is generated from.
 *
 * The organizing idea of the whole section is that this database is the only
 * thing allowed to assert a fact — the tailor selects rows and orders them, and
 * never writes prose, so it cannot invent a metric it was not given. That makes
 * this screen the place where the facts are checked, not a form.
 *
 * Which is why `confidence`, `sensitivity` and `as_of` are shown on every
 * achievement rather than hidden behind an edit affordance. A claim that a
 * model may not lead with, and a figure that will stop being true, are the two
 * things worth seeing at a glance across thirty bullets.
 *
 * One fetch on mount, one payload. The editor needs all of it before it can
 * draw anything and the whole thing is a few dozen rows, so six round trips
 * would buy nothing but latency.
 */

/* Five tabs at most (DESIGN.md §6), in the spec's order: the record
   (History), then Tailor and Coach (docs/specs/career.md), then Talks. The two
   pages you visit least, Compare (worked through over evenings) and Identity
   (set up once), share More (2026-11-06). Each keeps its own address:
   #compare and #identity still land on it, inside More. */
const TABS = tabsOf('career').map(({ id, label }) => ({ id, label }));
export const MORE = tabsOf('career').find((t) => t.id === 'more').pages;
// `more` too: the sidebar's link to the tab (opened in a new window, say)
// stands for whichever of its two pages was last open.
const PAGES = [...TABS, ...MORE].map((t) => t.id);
const MORE_KEY = 'career.more';

/** More's page last open on this device, else Compare. */
function lastMore() {
  let last = null;
  try { last = viewerStorage()?.getItem(MORE_KEY); } catch { /* convenience */ }
  return MORE.some((m) => m.id === last) ? last : MORE[0].id;
}

export default function CareerApp() {
  const [data, setData] = useState(null);
  const [stats, setStats] = useState(null);
  const [error, setError] = useState('');
  // In the address since Oct 26: a refresh or a link keeps the tab.
  // Coach stays where a first visit lands, as before the order changed.
  const [hashTab, setTab] = useHashTab(PAGES, { storageKey: 'career.tab', fallback: 'coach' });
  // #more is never a page of its own: it opens on More's last, and the
  // address follows.
  const tab = hashTab === 'more' ? lastMore() : hashTab;
  useEffect(() => { if (hashTab === 'more') setTab(tab); }, [hashTab, tab, setTab]);
  const inMore = MORE.some((m) => m.id === tab);
  // More reopens on the one of its two last open on this device, however it
  // was reached (an old #identity link included).
  useEffect(() => {
    if (!inMore) return;
    try { viewerStorage()?.setItem(MORE_KEY, tab); } catch { /* convenience */ }
  }, [inMore, tab]);
  const chooseTab = (id) => {
    if (id !== 'more') return setTab(id);
    return inMore ? undefined : setTab(lastMore());
  };
  const choosePage = (id) => setTab(id);
  // Tailor stays drawn, hidden, once it has been opened: a pasted posting and a
  // selection that cost a model call were both lost to a look at another tab.
  const [tailorOpened, setTailorOpened] = useState(false);
  if (tab === 'tailor' && !tailorOpened) setTailorOpened(true);

  const drawn = useRef(false);
  const load = useCallback(async () => {
    try {
      const [profile, counts] = await Promise.all([
        career.get('/profile'),
        career.get('/stats'),
      ]);
      // An answer without its lists (a proxy's error page, an old server) is
      // an empty record, not a crash.
      const record = profile && typeof profile === 'object' && !Array.isArray(profile) ? profile : {};
      setData({ ...record, roles: Array.isArray(record.roles) ? record.roles : [] });
      setStats(counts);
      drawn.current = true;
      setError('');
    } catch (err) {
      // A refresh that failed leaves what is on screen; the banner says it is not new.
      if (!drawn.current) setError(err.message || 'Could not load the profile.');
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useBackOnline(load);

  if (error) {
    return (
      <div className="career-empty">
        <h1 className="career-empty-title">Career</h1>
        <p className="career-error">{error}</p>
        <button type="button" className="btn btn-primary" onClick={load}>Try again</button>
      </div>
    );
  }

  if (!data) {
    return <div className="career-empty"><p>Loading&hellip;</p></div>;
  }

  /* Nothing imported yet. Worth saying plainly rather than showing an empty
     History tab, because the fix is a file on the volume and not a button
     anywhere on this screen. */
  const bare = !data.profile && data.roles.length === 0;

  return (
    <div className="career">
      <PullToRefresh onRefresh={load} />
      <header className="career-head">
        <div>
          <p className="career-eyebrow">Ground truth</p>
          <h1>{data.profile?.full_name || 'Career'}</h1>
          {data.profile?.location && (
            <p className="career-sub">
              {[data.profile.location, data.profile.email, data.profile.linkedin]
                .filter(Boolean).join('  ·  ')}
            </p>
          )}
        </div>
        {stats && <StatStrip stats={stats} />}
      </header>

      {bare ? (
        <div className="career-empty">
          <p>
            No history yet. Drop a <code>career-import.json</code> into the data
            volume and restart — it imports once and renames itself.
          </p>
        </div>
      ) : (
        <>
          <SectionTabs label="Career sections" tabs={TABS} current={inMore ? 'more' : tab} onChoose={chooseTab} />
          {inMore && (
            <div className="career-more" role="group" aria-label="More">
              {MORE.map((m) => (
                <button key={m.id} type="button" className="btn" aria-pressed={tab === m.id}
                  onClick={() => choosePage(m.id)}>{m.label}</button>
              ))}
            </div>
          )}

          {tab === 'coach' && <Coach data={data} onChanged={load} />}
          {(tab === 'tailor' || tailorOpened) && (
            <div hidden={tab !== 'tailor'}><Tailor data={data} onChanged={load} /></div>
          )}
          {tab === 'history' && <History data={data} onChanged={load} />}
          {tab === 'identity' && <Identity data={data} onChanged={load} />}
          {tab === 'talks' && <Talks data={data} onChanged={load} />}
          {tab === 'compare' && <Compare data={data} onChanged={load} />}
        </>
      )}
    </div>
  );
}

/**
 * The two counts on the right are the ones that matter, and they are the ones
 * nobody would think to ask for: how many claims a generated résumé may not
 * lead with, and how many carry a date that can quietly go stale.
 */
function StatStrip({ stats }) {
  const items = [
    { label: 'roles', value: stats.roles },
    { label: 'achievements', value: stats.achievements },
    { label: 'unverified', value: stats.unverified, warn: stats.unverified > 0 },
    { label: 'dated', value: stats.dated, warn: stats.dated > 0 },
  ];
  /* Only when there is one. A permanent "0 to review" is a number you stop
     seeing, which defeats the reason it is here. */
  if (stats.to_review > 0) {
    items.push({ label: 'to review', value: stats.to_review, warn: true });
  }
  return (
    <dl className="career-stats">
      {items.map((item) => (
        <div key={item.label} className={item.warn ? 'warn' : undefined}>
          <dt>{item.label}</dt>
          <dd>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
