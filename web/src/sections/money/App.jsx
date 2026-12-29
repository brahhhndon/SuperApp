import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react';
import { useBackOnline } from '../../shared/store/status.js';
import { useLocation, useNavigate } from 'react-router';
import { money } from '../../shared/api.js';
import SectionTabs, { useHashTab } from '../../shared/SectionTabs.jsx';
import { tabsOf } from '../../shared/sections.js';
import PullToRefresh from '../../shared/PullToRefresh.jsx';
import Overview from './Overview.jsx';
import Activity from './Activity.jsx';
import Spending from './Spending.jsx';
import Recurring from './Recurring.jsx';
import Connect from './Connect.jsx';
import Settings from './Settings.jsx';
import { asOfList } from '../../shared/asOf.js';
import { setPartnerName, whenLocal } from './lib.js';
import Icon from '../../shared/Icon.jsx';
import { useHideAmounts } from './hideAmounts.js';
import { useHeldReread } from './heldReread.js';
import Pending, { usePending } from '../../shared/Pending.jsx';
import { resumeLink, returningFromBank } from './plaidLink.js';
import useSameBank from './SameBank.jsx';

/**
 * Money: bank accounts, cards and Robinhood, read through Plaid and kept only
 * on the server (apps/money). The Money doc's Design tab is the spec.
 *
 * One question first, on Overview: how much is safe to spend before payday.
 * Everything else (bills, renewals, odd charges) reaches you through Needs you
 * and the brief, so these screens are where you look, not where you work.
 *
 * Nothing here is ever a private purchase's shop: the server's privacy gate
 * (apps/money/privacy.py) answers every request with the label instead, and
 * only the unlock route, behind Face ID, says more.
 */

const TABS = tabsOf('money');

export default function MoneyApp() {
  const [tab, setTab] = useHashTab(TABS.map((t) => t.id), { storageKey: 'money.tab' });
  const [status, setStatus] = useState(null);
  // A wait shows after 200ms and stays 400ms once shown (Pending.jsx).
  const waiting = usePending(!status);
  const [error, setError] = useState('');
  // Bumped after a sync or a new connection, so every tab reads again.
  const [version, setVersion] = useState(0);
  // The eye (roadmap X16): amounts blurred on this device, and always while
  // the app is in the background.
  const [hidden, toggleHidden] = useHideAmounts();

  const drawn = useRef(false);
  const load = useCallback(async () => {
    try {
      const next = await money.get('/status');
      // The partner's name (Settings), before any tab writes it.
      setPartnerName(next?.partner_name);
      setStatus(next);
      drawn.current = true;
      setError('');
    } catch (err) {
      // Only when there is nothing to show: a refresh that failed leaves the page as it was.
      if (!drawn.current) setError(err.message || 'Could not reach Money.');
    }
  }, []);

  useEffect(() => { load(); }, [load, version]);
  // The connection is back: the header reads again now, and the tab as soon as no sheet is
  // open and nothing is half typed, since a tab built again drops both (heldReread.js).
  // Activity reads itself again where it stands, so its picks and its Undos stay.
  const { ask: rereadTabs, onTyped } = useHeldReread(() => { if (tab !== 'activity') setVersion((v) => v + 1); });
  useBackOnline(() => { load(); rereadTabs(); });

  // A bank's OAuth sign-in comes back here with ?oauth_state_id=: finish the
  // connection it was for, then take the query off the address (review Nov 15).
  const location = useLocation();
  const navigate = useNavigate();
  const [linkNote, setLinkNote] = useState('');
  const [sameBank, chooseBank] = useSameBank();
  const returning = returningFromBank(location.search);
  // Read at the return, with this render's address (useEffectEvent), and run once per return.
  const finishReturn = useEffectEvent(() => {
    // The whole address the bank came back to, which Plaid needs as it was.
    const here = globalThis.location;
    const href = returningFromBank(here?.search || '') ? here.href
      : `${here?.origin || ''}${location.pathname}${location.search}`;
    const rest = new URLSearchParams(location.search);
    rest.delete('oauth_state_id');
    const search = rest.toString();
    navigate({ search: search ? `?${search}` : '', hash: location.hash }, { replace: true });
    resumeLink({ href, onChoose: chooseBank, onDone: () => setVersion((v) => v + 1) })
      .then((done) => { if (done) setLinkNote(typeof done === 'string' ? done : 'Connected'); })
      .catch((err) => setLinkNote(err.message || 'Could not finish connecting the bank.'));
  });
  // Once per return: the address is cleaned at once, so this runs again only on another.
  useEffect(() => { if (returning) finishReturn(); }, [returning]);

  const refresh = useCallback(async () => {
    try {
      await money.post('/sync', {});
    } catch {
      // The schedule syncs anyway; a failed tap still re-reads what is there.
    }
    setVersion((v) => v + 1);
  }, []);

  if (error) {
    return (
      <div className="money-page">
        <h1 className="money-title">Money</h1>
        <p className="money-error" role="alert">{error}</p>
        <button type="button" className="btn btn-primary" onClick={load}>Try again</button>
      </div>
    );
  }
  if (!status || waiting) return waiting ? <div className="money-page"><Pending label="Opening Money" /></div> : null;

  // The first-run page only when nothing at all is connected: the partner's `logins` lists
  // only the connections she made, so it is empty for her while his banks fill every screen
  // (review Nov 15). An older server without `connected` falls back to the list.
  const connected = status.connected ?? Boolean(status.logins?.length);
  const note = linkNote && <p className="money-dim" role="status">{linkNote}</p>;
  if (!connected) {
    return <>{note}{sameBank}<Connect status={status} onConnected={() => setVersion((v) => v + 1)} /></>;
  }

  // The newest sync of any login: what every figure below is as of.
  const synced = status.synced_at
    ?? (status.logins || []).map((l) => l.synced_at).filter(Boolean).sort().at(-1);
  return (
    <div className="money-page" onChangeCapture={onTyped}>
      {sameBank}
      <PullToRefresh onRefresh={refresh} />
      <header className="money-head">
        <h1 className="money-title">Money</h1>
        <div className="money-head-tools">
          {synced && <p className="money-dim">Updated {whenLocal(synced)}</p>}
          <button type="button" className="btn btn-icon" aria-pressed={hidden} onClick={toggleHidden}
            aria-label="Hide amounts" title={hidden ? 'Show amounts' : 'Hide amounts'}>
            <Icon name={hidden ? 'eye-off' : 'eye'} />
          </button>
        </div>
      </header>
      {/* "Updated" is the newest bank's. One that hasn't been read since is named, on every tab. */}
      {status.behind?.length > 0 && <p className="money-dim">Not updated: {asOfList(status.behind)}</p>}
      {note}
      <SectionTabs label="Money" tabs={TABS} current={tab} onChoose={setTab} />
      {tab === 'overview' && <Overview key={version} status={status} onReconnected={() => setVersion((v) => v + 1)} />}
      {tab === 'activity' && <Activity key={version} />}
      {tab === 'spending' && <Spending key={version} />}
      {tab === 'recurring' && <Recurring key={version} />}
      {tab === 'settings' && <Settings key={version} onChanged={() => load()} />}
    </div>
  );
}
