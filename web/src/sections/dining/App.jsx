import React, { lazy, Suspense, useCallback, useEffect, useEffectEvent, useMemo, useState, useRef } from "react";
import { useLocation } from "react-router";
import PullToRefresh from "../../shared/PullToRefresh.jsx";
import { useBackOnline } from "../../shared/store/status.js";
import { shortMoment, twelveHour } from "../../shared/time.js";
import api from "./api.js";
import { usePlanning } from "./planning.jsx";
import { readNight, useOpenNight } from "./useOpenNight.js";
import AdminScreen from "./components/AdminScreen.jsx";
import AlarmsPanel from "./components/AlarmsPanel.jsx";
import NextUp from "./components/NextUp.jsx";
import DropCheckPanel from "./components/DropCheckPanel.jsx";
import DiscoveriesScreen from "./components/DiscoveriesScreen.jsx";
import DiningNav, { PlacesSwitch, screenOf } from "./components/DiningNav.jsx";
import Board, { useWideScreen } from "../../shared/Board.jsx";
import Launchpad from "./components/Launchpad.jsx";
import AirportBoard from "./components/AirportBoard.jsx";
import Calendar from "./components/Calendar.jsx";
import NightDetail, { plannedHere } from "./components/NightDetail.jsx";
import PlannedNights from "./components/PlannedNights.jsx";
import PrimeSpeedPanel from "./components/PrimeSpeedPanel.jsx";
import ScanQueue from "./components/ScanQueue.jsx";
import { useArrangement } from "../../shared/arrange.js";
import ArrangeButton from "../../shared/ArrangeButton.jsx";
import InfoHint from "../../shared/InfoHint.jsx";

const Sheet = lazy(() => import("../../shared/Sheet.jsx"));

/* The panels under the calendar on a phone and a laptop, in your order and
   with the ones you don't use hidden, kept on this device (arrange.js;
   2026-11-01). On a wide screen the board arranges them instead. */
const PHONE_PANELS = [
  { id: "scan", name: "Live scan" },
  { id: "drops", name: "Drop checks" },
  { id: "alarms", name: "Drop alarms" },
  { id: "prime", name: "What the scans taught" },
  { id: "planned", name: "Planned nights" },
];

/**
 * The Google Calendar line. Not connected, it says so in plain words and
 * keeps the setup steps in a sheet: the server's own message ("No Google
 * token yet. Run scripts/authorize.py…") was developer text on the main
 * screen (section audit, 2026-11-06). The sheet still shows it, quietly, as
 * what the server reported.
 */
function StatusBar({ status, onSync, syncing }) {
  const [howOpen, setHowOpen] = useState(false);
  // Mounted from the first open on, closed by `open`, as kitchen's sheet is:
  // torn out on close, it vanished with no slide away.
  const [howUsed, setHowUsed] = useState(false);
  if (!status) return null;
  const { authorized, message, scheduler_running: scheduler, last_synced_row_at: lastRow } =
    status;

  return (
    <div className="dn-statusbar">
      <span className={`dn-dot-live ${authorized ? "on" : "off"}`} />
      <span className="grow">
        {authorized
          ? `Google Calendar connected${
              scheduler ? " · syncing on a schedule" : " · scheduled sync starts on next restart"
            }${lastRow ? ` · last synced ${shortMoment(lastRow)}` : ""}`
          : "Google Calendar isn't connected"}
      </span>
      {authorized ? (
        <button type="button" className="btn" onClick={onSync} disabled={syncing}>
          {syncing ? "Syncing…" : "Sync now"}
        </button>
      ) : (
        <>
          <button type="button" className="btn btn-ghost" onClick={() => { setHowUsed(true); setHowOpen(true); }}>
            How to connect
          </button>
          <a className="btn" href="/auth/google/start">
            Connect Google ↗
          </a>
          {howUsed && (
            <Suspense fallback={null}>
              <Sheet open={howOpen} onClose={() => setHowOpen(false)} title="Connect Google Calendar"
                titleId="dn-connect-title" scope="section-dining" closeLabel="Close the steps">
                <ConnectSteps canWebFlow={status.can_start_web_flow} message={message} />
              </Sheet>
            </Suspense>
          )}
        </>
      )}
    </div>
  );
}

/** The steps, for the sheet. Exported for its test. */
export function ConnectSteps({ canWebFlow, message }) {
  return (
    <div className="dn-connect">
      <p>Date Night reads your calendar to dim the busy nights, and writes holds and drop alarms to it.</p>
      <ol>
        {canWebFlow && (
          <li>Tap <b>Connect Google</b> and sign in with the account whose calendar you use. That&apos;s all.</li>
        )}
        <li>
          {canWebFlow ? "If that page won't open, on" : "On"} a Mac with a browser, run{" "}
          <code>scripts/authorize.py</code> from <code>apps/dining</code> and sign in when it opens Google.
        </li>
        <li>Copy the <code>token.json</code> it writes into the app&apos;s data directory on the server.</li>
        <li>Come back here and pull to refresh. The dot turns green and says connected.</li>
      </ol>
      {message && <p className="dn-connect-said">What the server reported: {message}</p>}
    </div>
  );
}

/** What an action answered, with its Undo when it has one. Announced: three of the four screens drew it silently. */
function Said({ toast, onAct }) {
  return (
    <div role="status">
      {toast && (
        <div className={`dn-toast${toast.isError ? " err" : ""}${toast.action ? " has-action" : ""}`}>
          {toast.message}
          {toast.action && (
            <button type="button" className="btn" onClick={() => onAct(toast.action)}>{toast.action.label}</button>
          )}
        </div>
      )}
    </div>
  );
}

export default function App() {
  const [months, setMonths] = useState([]);
  const [monthIndex, setMonthIndex] = useState(0);
  // A board of panels on a wide screen (Board.jsx); the page's own layout below it.
  const wide = useWideScreen();
  // The night tapped: in the address where it is a sheet (useOpenNight.js).
  const { picked, pick, close: closeNight, readAddress } = useOpenNight(wide);
  // The night a wide screen opened on by itself, kept once chosen (below).
  const [auto, setAuto] = useState(null);
  const [night, setNight] = useState(null);
  const [plans, setPlans] = useState([]);
  const [status, setStatus] = useState(null);

  const [scanMode, setScanMode] = useState(false);
  const [scanDates, setScanDates] = useState([]);
  const [queue, setQueue] = useState(null);

  const [alarms, setAlarms] = useState(null);
  const [alarmsBusy, setAlarmsBusy] = useState(false);
  const [dropChecks, setDropChecks] = useState([]);
  const [dropVerdicts, setDropVerdicts] = useState({});
  const [dropBusy, setDropBusy] = useState(false);
  const [primeReport, setPrimeReport] = useState(null);
  const [openBuckets, setOpenBuckets] = useState({});
  const [openCards, setOpenCards] = useState({});
  const [busyPlanId, setBusyPlanId] = useState(null);
  const [syncing, setSyncing] = useState(false);
  const [primeBusy, setPrimeBusy] = useState(false);
  const [toast, setToast] = useState(null);
  const [fatal, setFatal] = useState(null);

  // Two screens, no router: the hash is enough, and it means the admin view is
  // linkable and survives a refresh.
  const [route, setRoute] = useState(() => window.location.hash);
  useEffect(() => {
    const follow = () => setRoute(window.location.hash);
    window.addEventListener("hashchange", follow);
    // The phone's Back button after `go`: pushState makes no hashchange.
    window.addEventListener("popstate", follow);
    return () => {
      window.removeEventListener("hashchange", follow);
      window.removeEventListener("popstate", follow);
    };
  }, []);
  // And a link from elsewhere in the app (the palette, Needs-you): the router
  // moves with pushState too, which neither event above sees. The trip's
  // "Open the trip" did nothing for the same reason (Oct 25).
  const location = useLocation();
  useEffect(() => { setRoute(window.location.hash); readAddress(); }, [location.key, readAddress]);

  // Moving between screens sets the screen itself, then the address. Setting
  // only the hash and waiting for hashchange was "Back to the tracker", and
  // on the phone that tap sometimes did nothing at all.
  // `went` counts the taps, for a screen that is open already to follow its new address.
  const [went, setWent] = useState(0);
  const go = useCallback((hash) => {
    const { pathname, search } = window.location;
    try {
      // The marks of what is open (a night, a form over it) are its own entry's, not this one's. A
      // form's entry is taken over: it goes with its tab, and Back would stop on it for nothing.
      const { sheet, detail: _, ...state } = window.history.state || {};
      window.history[sheet ? "replaceState" : "pushState"](state, "", pathname + search + (hash || ""));
    } catch {
      /* the screen still changes */
    }
    setRoute(hash || "");
    setWent((n) => n + 1);
    readAddress();
    window.scrollTo(0, 0);
  }, [readAddress]);
  const nav = <DiningNav route={route} go={go} />;
  const phonePanels = useArrangement("dining:panels", PHONE_PANELS);


  // The dismiss timer is tracked so a second message cancels the first one's.
  // Untracked, two toasts in quick succession shared a clock: the first timer
  // fired on schedule and took the *second* message off screen early — a
  // "Saved" that vanished after a second because a "Synced" preceded it.
  const toastTimer = useRef(null);
  // `action`, an Undo ({ label, run }), stays long enough to reach.
  const say = useCallback((message, isError = false, action = null) => {
    if (toastTimer.current) clearTimeout(toastTimer.current);
    setToast({ message: twelveHour(message), isError, action });
    toastTimer.current = setTimeout(() => {
      toastTimer.current = null;
      setToast(null);
    }, action ? 8000 : isError ? 6000 : 3000);
  }, []);
  const runAction = useCallback((action) => {
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = null;
    setToast(null);
    action.run();
  }, []);

  useEffect(() => () => {
    if (toastTimer.current) clearTimeout(toastTimer.current);
  }, []);

  const guard = useCallback(
    async (work, successMessage) => {
      try {
        const result = await work();
        if (successMessage) say(successMessage);
        return result;
      } catch (error) {
        say(error.message || String(error), true);
        return null;
      }
    },
    [say]
  );

  const loadMonths = useCallback(async () => {
    const data = await api.months();
    setMonths(data);
    return data;
  }, []);

  const loadPlans = useCallback(async () => {
    setPlans(await api.plans());
  }, []);

  const loadStatus = useCallback(async () => {
    setStatus(await api.syncStatus());
  }, []);

  const loadAlarms = useCallback(async () => {
    setAlarms(await api.alarms());
  }, []);

  const loadDropChecks = useCallback(async () => {
    setDropChecks(await api.dropChecksPending());
  }, []);

  // Recording answers with the verdict for that restaurant, so the panel can
  // say "two observations agree, apply it?" without a second round trip.
  const recordDropCheck = useCallback(async (payload) => {
    setDropBusy(true);
    try {
      await guard(async () => {
        const verdict = await api.recordDropCheck(payload);
        setDropVerdicts((v) => ({ ...v, [payload.restaurant_id]: verdict }));
        await loadDropChecks();
      });
    } finally {
      setDropBusy(false);
    }
  }, [loadDropChecks, guard]);

  const acceptDropCheck = useCallback(async (restaurantId) => {
    setDropBusy(true);
    try {
      await guard(async () => {
        await api.acceptDropCheck(restaurantId);
        setDropVerdicts((v) => {
          const next = { ...v };
          delete next[restaurantId];
          return next;
        });
        // The drop hour may have moved, so the alarms and the restaurant list
        // both describe something that is no longer true.
        await Promise.all([loadDropChecks(), loadAlarms(), loadMonths()]);
      });
    } finally {
      setDropBusy(false);
    }
  }, [loadDropChecks, loadAlarms, loadMonths, guard]);

  // Which night was asked for last: a slower answer for a night tapped before it
  // is dropped, not drawn under the newer one's highlight, where "Plan this
  // night" then planned the earlier night (review, 2026-11-15).
  const nightAsked = useRef(0);
  // The night on the screen, and one that could not be read: { date, message }. The night before used to
  // stay under the new one's outline, and nothing read the new one again (2026-12-28).
  const drawn = useRef(null);
  const [nightProblem, setNightProblem] = useState(null);
  const loadNight = useCallback(async (date) => {
    const ask = ++nightAsked.current;
    const draw = (next, problem = null) => {
      drawn.current = next && date;
      setNight(next);
      setNightProblem(problem);
    };
    if (!date) {
      draw(null);
      return;
    }
    try {
      const answer = await api.night(date);
      if (ask === nightAsked.current) draw(answer);
    } catch (error) {
      if (ask !== nightAsked.current) return;
      if (drawn.current === date) throw error;            // read again: what is there stays
      draw(null, { date, message: error.message || String(error) });
    }
  }, []);

  // First paint, and whatever `retry` re-triggers.
  const [attempt, setAttempt] = useState(0);
  // Nothing below the title renders until the first load is in. Rendering the
  // empty tracker first and filling it after made the sync banner arrive above
  // a calendar already on screen and push all of it down (a 0.71 layout shift
  // on a throttled phone). Content appearing in empty space is not a shift.
  const [loaded, setLoaded] = useState(false);

  // All five arrive in one answer and are set in one batch (React renders
  // them as one update). Setting each as it arrived drew the calendar, then
  // pushed it down when the sync bar above it landed a moment later: a layout
  // shift of 0.71 in Lighthouse's mobile run, where 0.1 is "poor". One answer
  // because index.html can start it before this code has run; five could not
  // (app/routers/first_screen.py).
  const loadFirst = useCallback(async () => {
    const first = await api.firstScreen();
    setMonths(first.months);
    setPlans(first.plans);
    setStatus(first.status);
    setAlarms(first.alarms);
    setDropChecks(first.drop_checks);
    // What the answers settled and nobody has applied yet: kept on this page
    // alone, "Use 09:00" was lost on a reload.
    setDropVerdicts(Object.fromEntries((first.drop_proposals || []).map((v) => [v.restaurant_id, v])));
    return first;
  }, []);
  useEffect(() => {
    (async () => {
      try {
        const first = await loadFirst();
        // A night the address opened: its month under it.
        const asked = readNight(window.location.hash);
        const at = first.months.findIndex((m) => asked?.startsWith(`${m.year}-${String(m.month).padStart(2, "0")}`));
        if (at > 0) setMonthIndex(at);
        setFatal(null);
        setLoaded(true);
      } catch (error) {
        setFatal(error.message || String(error));
      }
    })();
  }, [attempt, loadFirst]);

  const month = months[monthIndex];
  // Desktop master-detail (Wave 3): auto-select the first upcoming planned or
  // winnable night so the docked NightDetail panel is immediately useful
  // instead of blank. Never runs on phones/tablets where detail is a sheet.
  // The choice is kept, not worked out again on every render: worked out again,
  // a plan cancelled on that night (the months reload) moved the panel to
  // another night under him. A new month, or closing, chooses afresh.
  const monthKey = month ? `${month.year}-${month.month}` : '';
  const defaultDate = wide && loaded && !scanMode && month?.days?.length
    ? (month.days.find((d) => !d.is_past && d.selectable && d.planned_name)
      || month.days.find((d) => !d.is_past && d.selectable && d.winnable > 0)
      || month.days.find((d) => !d.is_past && d.selectable))?.date || null
    : null;
  if (defaultDate && auto?.month !== monthKey) setAuto({ month: monthKey, date: defaultDate });
  const autoDate = wide && !scanMode && auto?.month === monthKey ? auto.date : null;
  const selected = picked ?? autoDate;

  // The night on screen now, for what reloads it after an action. A slow one
  // (Check now asks the platform) finished with the date it was tapped on, and
  // drew that night under the highlight of the one tapped since.
  const showing = useRef(selected);
  useEffect(() => { showing.current = selected; }, [selected]);
  const reloadNight = useCallback(() => loadNight(showing.current), [loadNight]);
  // `useBackOnline` speaks only when a saved copy was on the screen, and this night has none.
  const problem = nightProblem?.date === selected ? nightProblem : null;
  const readFailed = useEffectEvent(() => { if (problem) reloadNight(); });
  useEffect(() => {
    const online = () => readFailed();
    window.addEventListener("online", online);
    return () => window.removeEventListener("online", online);
  }, []);

  // Every new date starts folded, categories and cards alike, but for what the
  // night itself unfolds (NightDetail: the places you can probably still book).
  useEffect(() => {
    setOpenBuckets({});
    setOpenCards({});
    guard(() => loadNight(selected));
  }, [selected, loadNight, guard]);

  // The queue is derived server-side so the "which of these is ambiguous"
  // rule lives in exactly one place. Only the answer for the dates still
  // selected is drawn: a slower answer for [Fri, Sat] landing after Sat was
  // untapped, or after Clear, showed Saturday's nights again, and a live check
  // went on a night no longer wanted (review, 2026-11-20).
  useEffect(() => {
    if (!scanDates.length) {
      setQueue(null);
      return undefined;
    }
    let live = true;
    guard(async () => {
      const answer = await api.scanQueue({ dates: scanDates });
      if (live) setQueue(answer);
    });
    return () => { live = false; };
  }, [scanDates, guard]);

  const selectDay = (day) => {
    if (scanMode) {
      setScanDates((prev) =>
        prev.includes(day.date) ? prev.filter((d) => d !== day.date) : [...prev, day.date].sort()
      );
      return;
    }
    if (problem?.date === day.date) reloadNight();
    else pick(day.date);
  };

  const jumpTo = (date) => {
    const index = months.findIndex((m) => date.startsWith(`${m.year}-${String(m.month).padStart(2, "0")}`));
    if (index >= 0) setMonthIndex(index);
    setScanMode(false);
    pick(date);
  };

  const refreshAfterChange = async () => {
    await Promise.all([loadMonths(), loadPlans(), reloadNight()]);
  };
  // Pull down from the top to refresh (phase 2.6): the calendar, the plans,
  // the open night and the alarms, the same set a return from Restaurants reads.
  const pullRefresh = useCallback(
    () => Promise.all([loadMonths(), loadPlans(), reloadNight(), loadAlarms()]),
    [loadMonths, loadPlans, reloadNight, loadAlarms],
  );

  // The app is back: the same set again.
  const readAgain = () => { if (loaded) guard(pullRefresh); };
  // The connection is: that, and the first screen's own address, which the page may have been drawn from.
  useBackOnline(() => { if (loaded) guard(() => Promise.all([loadFirst(), pullRefresh()])); });
  const again = useEffectEvent(readAgain);
  useEffect(() => {
    const back = () => { if (document.visibilityState === "visible") again(); };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);

  // Leaving Restaurants by any way — a tab, Back, the phone's Back — refreshes
  // what the night view reads: stars, drop times and speeds all feed it.
  const lastScreen = useRef(screenOf(route));
  useEffect(() => {
    const was = lastScreen.current;
    lastScreen.current = screenOf(route);
    if (was === "#admin" && lastScreen.current !== "#admin") {
      refreshAfterChange();
      loadAlarms();
    }
  }, [route]); // eslint-disable-line react-hooks/exhaustive-deps

  // One for every tab, so an Undo tapped after leaving Restaurants still refreshes the calendar.
  // `planned` counts the changes, for the open restaurant to read its nights again.
  const [planned, setPlanned] = useState(0);
  const planning = usePlanning({
    say,
    onChanged: async () => { setPlanned((n) => n + 1); await refreshAfterChange(); },
  });
  const planRestaurant = (restaurant) =>
    plannedHere(night, restaurant) ? planning.unplan(night.date) : planning.plan(restaurant, night.date);

  const toggleStar = async (restaurant) =>
    guard(async () => {
      await api.updateRestaurant(restaurant.id, { starred: !restaurant.starred });
      // The night view carries the star state, and the alarm list is derived
      // from it — both have to catch up.
      await Promise.all([reloadNight(), loadAlarms()]);
    });

  const syncAlarms = async () => {
    setAlarmsBusy(true);
    try {
      const result = await guard(() => api.syncAlarms());
      if (result) {
        say(result.message, !result.ok);
        await loadAlarms();
      }
    } finally {
      setAlarmsBusy(false);
    }
  };

  const deleteAlarm = async (alarm) =>
    guard(async () => {
      await api.deleteAlarm(alarm.id);
      await loadAlarms();
    });

  // Hers: her own calendar's Disconnect (her alarms come off it).
  const disconnectMyCalendar = async () => {
    setAlarmsBusy(true);
    try {
      const result = await guard(() => api.disconnectMyCalendar());
      if (result) {
        say(result.removed ? `Disconnected. ${result.removed} alarm(s) taken off your calendar.` : "Disconnected.");
        await loadAlarms();
      }
    } finally {
      setAlarmsBusy(false);
    }
  };

  const logScan = async (payload) =>
    guard(async () => {
      await api.logScan(payload);
      await reloadNight();
      setPrimeReport(null);
    }, "Check logged.");

  // Check now: the server asks the platform and records what it said. The
  // toast carries the answer, and the night reloads so the card's verdict
  // becomes the live one. Errors (a link Resy doesn't know, the platform
  // down) arrive as the server's sentence through guard().
  const liveCheck = async (payload) =>
    guard(async () => {
      const result = await api.liveCheck(payload);
      await reloadNight();
      setPrimeReport(null);
      say(result.message);
      return result;
    });

  const saveBlock = async (block) =>
    guard(async () => {
      await api.saveBlock(block);
      await refreshAfterChange();
    }, "Calendar updated.");

  const deleteBlock = async (block) =>
    guard(async () => {
      await api.deleteBlock(block.id);
      await refreshAfterChange();
    }, "Calendar updated.");

  const addHold = async (plan) => {
    setBusyPlanId(plan.id);
    try {
      await guard(async () => {
        await api.createHold(plan.id);
        await Promise.all([loadPlans(), reloadNight()]);
      }, "Hold added to Google Calendar.");
    } finally {
      setBusyPlanId(null);
    }
  };

  const dropHold = async (plan) => {
    setBusyPlanId(plan.id);
    try {
      await guard(async () => {
        await api.removeHold(plan.id);
        await loadPlans();
      }, "Hold removed.");
    } finally {
      setBusyPlanId(null);
    }
  };

  const setSurprise = async (plan, surprise) => {
    setBusyPlanId(plan.id);
    try {
      await guard(async () => {
        await api.updatePlan(plan.id, { surprise });
        await loadPlans();
      }, surprise
        ? `${plan.display_name} is a surprise: the calendar says only Busy, and Money hides what you pay there from the day you planned it.`
        : `${plan.display_name} is no longer a surprise.`);
    } finally {
      setBusyPlanId(null);
    }
  };

  const syncNow = async () => {
    setSyncing(true);
    try {
      const result = await guard(() => api.sync());
      if (result) {
        say(
          result.ok
            ? `${result.message} (+${result.created} new, ${result.updated} changed, ${result.removed} cleared)`
            : result.message,
          !result.ok
        );
        await Promise.all([loadMonths(), loadStatus(), reloadNight()]);
      }
    } finally {
      setSyncing(false);
    }
  };

  const refreshPrime = async () => {
    setPrimeBusy(true);
    try {
      await guard(async () => setPrimeReport(await api.primeSpeedPreview()));
    } finally {
      setPrimeBusy(false);
    }
  };

  const applyPrime = async () => {
    setPrimeBusy(true);
    try {
      await guard(async () => {
        const result = await api.primeSpeedApply();
        setPrimeReport(result);
        await reloadNight();
        await loadMonths();
        say(`Applied ${result.changed} change${result.changed === 1 ? "" : "s"}.`);
      });
    } finally {
      setPrimeBusy(false);
    }
  };

  const legendWinnable = useMemo(() => {
    if (!month) return 0;
    return month.days.reduce((best, day) => Math.max(best, day.winnable), 0);
  }, [month]);

  const screen = screenOf(route);
  if (screen === "#board") {
    return (
      <>
        {nav}
        <AirportBoard route={route} go={go} say={say} />
        <Said toast={toast} onAct={runAction} />
      </>
    );
  }

  if (screen === "#launchpad") {
    return (
      <>
        {nav}
        <Launchpad route={route} onClose={() => go("#board")} />
      </>
    );
  }

  // Restaurants' two lists. One answer for both, so the switch stays where it is, with the
  // keyboard on it. A pre-filled create from Discoveries arrives as "#admin?discovery=42".
  if (screen === "#admin" || screen === "#discoveries") {
    return (
      <>
        {nav}
        <PlacesSwitch screen={screen} go={go} />
        {screen === "#admin" ? (
          <AdminScreen say={say} planning={planning} planned={planned} went={went}
            onClose={() => go("")} />
        ) : (
          <DiscoveriesScreen say={say} />
        )}
        {planning.ask}
        <Said toast={toast} onAct={runAction} />
      </>
    );
  }

  if (fatal) {
    return (
      <div className="dn-root">
        <p className="dn-eyebrow">Date Night</p>
        <h1 className="dn-title">Can't reach the API</h1>
        <p className="dn-sub">{fatal}</p>
        {/* Without this the section stays broken until a full page reload —
            and the usual cause is the tunnel blinking, which fixes itself in
            seconds. Telling someone to reload the page to recover from a
            three-second outage is the app failing twice. */}
        <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>
          Try again
        </button>
      </div>
    );
  }

  // The tracker's pieces, built once and laid out two ways: the page's own
  // layout on a phone and a laptop, a board of panels on a wide screen.
  const calendarNode = (
      <div className="dn-plan-main">
      <Calendar
        month={month}
        months={months}
        selected={selected}
        scanDates={scanDates}
        onSelect={selectDay}
        onPrev={() => {
          setMonthIndex((i) => Math.max(0, i - 1));
          closeNight();
        }}
        onNext={() => {
          setMonthIndex((i) => Math.min(months.length - 1, i + 1));
          closeNight();
        }}
        canPrev={monthIndex > 0}
        canNext={monthIndex < months.length - 1}
      />

      <div className="dn-legend">
        <span>
          <i>{legendWinnable || 4}</i> fast-selling {(legendWinnable || 4) === 1 ? 'spot' : 'spots'} still winnable
        </span>
        <span>Dimmed — unavailable</span>
        <span>
          <i>·</i> today
        </span>
        <InfoHint label="How sell-out speeds and checks work" title="How speeds and checks work">
          <p><b>Sell-out speeds are patterns, not guarantees.</b></p>
          <ul>
            <li>They come from reservation-monitoring services and restaurant interviews.</li>
            <li>Where sources disagree on a drop time you'll see a ⚠ on the card.</li>
            <li>Reserve links go straight to the venue's page where confirmed (the outlined button); the rest are general search links.</li>
          </ul>
          <p><b>"Open" and "likely tight" are estimates until you check.</b></p>
          <ul>
            <li>On a Resy restaurant, Check now asks the booking site (Resy, OpenTable, SevenRooms or Tock) what is open that night, and the card shows the answer for a few hours.</li>
            <li>It is read-only and anonymous: it never books or signs in, and nothing checks on a schedule.</li>
            <li>Elsewhere, queue the night in Live scan and log what you find.</li>
            <li>Both kinds of check build the 6:00–8:00pm ratings.</li>
          </ul>
        </InfoHint>
      </div>
      </div>
  );
  const nightNode = (
      <NightDetail
        night={night}
        problem={problem}
        onRetry={reloadNight}
        docked={wide}
        covered={planning.asking}
        openBuckets={openBuckets}
        toggleBucket={(id, open) => setOpenBuckets((prev) => ({ ...prev, [id]: open ?? !prev[id] }))}
        openCards={openCards}
        toggleCard={(id) => setOpenCards((prev) => ({ ...prev, [id]: !prev[id] }))}
        onPlan={planRestaurant}
        onConfirm={planning.confirm}
        onRemove={planning.remove}
        onTable={planning.plan}
        onLogScan={logScan}
        onLiveCheck={liveCheck}
        onToggleStar={toggleStar}
        onSaveBlock={saveBlock}
        onDeleteBlock={deleteBlock}
        onClose={() => { nightAsked.current += 1; closeNight(); setAuto(null); setNight(null); setNightProblem(null); }}
      />
  );
  const nextUpNode = <NextUp alarms={alarms} dropChecks={dropChecks} plans={plans} near={false} go={go} />;
  const scanNode = (
      <ScanQueue
        scanMode={scanMode}
        scanDates={scanDates}
        queue={queue}
        onToggleMode={() => setScanMode((prev) => !prev)}
        onRemoveDate={(date) => setScanDates((prev) => prev.filter((d) => d !== date))}
        onClear={() => setScanDates([])}
      />
  );
  const dropNode = (
      <DropCheckPanel
        pending={dropChecks}
        verdicts={dropVerdicts}
        onRecord={recordDropCheck}
        onAccept={acceptDropCheck}
        busy={dropBusy}
      />
  );
  const alarmsNode = (
      <AlarmsPanel
        status={alarms}
        onSync={syncAlarms}
        onDelete={deleteAlarm}
        onDisconnect={disconnectMyCalendar}
        busy={alarmsBusy}
      />
  );
  const primeNode = (
      <PrimeSpeedPanel
        report={primeReport}
        onRefresh={refreshPrime}
        onApply={applyPrime}
        busy={primeBusy}
      />
  );
  const plannedNode = (
      <PlannedNights
        plans={plans}
        googleReady={Boolean(status && status.authorized)}
        onJump={jumpTo}
        onRemove={planning.remove}
        onHold={addHold}
        onRemoveHold={dropHold}
        onConfirm={planning.confirm}
        onSurprise={setSurprise}
        busyId={busyPlanId}
      />
  );

  return (
    <>
    {nav}
    <PullToRefresh onRefresh={pullRefresh} />
    <div className={`dn-root${wide ? " is-board" : ""}`}>
      <p className="dn-eyebrow">For two</p>
      <h1 className="dn-title">Date Night</h1>
      {/* `intro` marks this as the one standfirst that is pure description —
          it says what the app is, which is worth reading once and is read on
          every open, so the phone stylesheet drops it. The other four
          `dn-sub`s are not description: one carries a fatal error's detail,
          one tells you to leave the launch pad awake or it does not work. */}
      {/* The intro paragraph that stood here is gone at every width. The
          comment above already made the case for dropping it — "worth reading
          once and read on every open" — and then dropped it only on phones.
          A laptop reader opens this section as often as a phone reader does.
          The scoring it explained is on the screen it explains: a night's
          number, and the legend beside the calendar. */}

      {!loaded ? <div className="dn-loading" aria-busy="true" /> : (<>
      {/* A release within twelve hours, above everything: under fourteen nights it took a long scroll to find. */}
      <NextUp alarms={alarms} dropChecks={dropChecks} plans={plans} near go={go} />
      <StatusBar status={status} onSync={syncNow} syncing={syncing} />

      {wide ? (
        <Board id="dining" label="Date Night" panels={[
          { id: 'calendar', title: 'Calendar', size: 'half', node: calendarNode },
          { id: 'night', title: 'The night', size: 'half', sticky: true, node: nightNode },
          { id: 'next', title: 'Next up', size: 'full', node: nextUpNode },
          { id: 'planned', title: 'Planned nights', size: 'third', node: plannedNode },
          { id: 'scan', title: 'Live scan', size: 'third', node: scanNode },
          { id: 'alarms', title: 'Drop alarms', size: 'third', node: alarmsNode },
          { id: 'drops', title: 'Drop checks', size: 'third', node: dropNode },
          { id: 'prime', title: 'What the scans taught', size: 'third', node: primeNode },
        ]} />
      ) : (
      <>
      {/* **The night you pick and what is on it, in one block.**

          `NightDetail` used to render last, after six other panels: clicking a
          date at y=486 put the answer at y=1442 — 956px away and 682px below
          the fold, with nothing scrolling you there. You had to go and find the
          result of your own click.

          Below the Large size class (1200px) it is a sheet over the calendar, which is also why it has
          a close button only at that width. Above it, the screen is a board
          (Board.jsx) and the detail is a docked panel beside the calendar. */}
      <div className="dn-plan">
      {calendarNode}
      {nightNode}
      </div>

      {/* One line, above five panels that are mostly about the same moment. It does nothing: a
          summary that grows buttons becomes a sixth panel. A release that is near stands at the top. */}
      {nextUpNode}

      {/* **Five panels about the same moment, side by side instead of stacked.**
          `auto-fit`, and four of them return `null` when they have nothing to
          say; `align-items: start` so a tall one does not stretch the rest. */}
      <div className="dn-panels">
      {phonePanels.shown.map(({ id }) => (
        <React.Fragment key={id}>
          {{ scan: scanNode, drops: dropNode, alarms: alarmsNode, prime: primeNode, planned: plannedNode }[id]}
        </React.Fragment>
      ))}
      </div>
      <ArrangeButton arrangement={phonePanels} title="Arrange Date Night" label="Date Night's panels" />
      </>
      )}
      </>)}

      {planning.ask}
      <Said toast={toast} onAct={runAction} />
    </div>
    </>
  );
}
