import React, { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import FilterChips from "../../../shared/FilterChips.jsx";
import Pending from "../../../shared/Pending.jsx";
import StatusPill from "../../../shared/StatusPill.jsx";
import SwipeRow from "../../../shared/SwipeRow.jsx";
import { noteServerTime, useNow } from "../../../shared/store/clock.js";
import { setLiveDrop } from "../../../shared/store/live.js";
import api from "../api.js";
import {
  countdown, dropOf, dueForDropMode, groupDrops, nightsByWeek, sameMinute, STATUS_LOOK, targetLine,
} from "../board.js";
import { LaunchLink } from "./DiningNav.jsx";
import DropMode from "./DropMode.jsx";

const Sheet = lazy(() => import("../../../shared/Sheet.jsx"));

/**
 * The airport board (docs/specs/date-night.md, "Phone"): the next drop on
 * top, then Drops | Nights. One line per target: status on the left, the
 * restaurant and "Sat 11/22 · 2 · 6:00–8:00pm" in the middle, the countdown
 * over its clock time on the right. A swipe offers Skip and Edit window, and
 * the row's More button the same, for a tap.
 *
 * The view, the Winnable-only toggle and an open Drop mode live in the
 * address (`#board?view=nights&winnable=1`, `#board?drop=12`). Drop mode also
 * opens by itself while this screen is open, two minutes before a drop.
 *
 * Her board (the partner) is hers alone: the server sends her targets, never
 * a surprise's restaurant or evening.
 */

export function paramsOf(route) {
  const q = String(route || "").split("?")[1] || "";
  return new URLSearchParams(q);
}

function hashFor(params) {
  const q = params.toString();
  return `#board${q ? `?${q}` : ""}`;
}

function Pill({ status }) {
  const look = STATUS_LOOK[status] || STATUS_LOOK.planned;
  return <StatusPill tone={look.tone} look={look.look} icon={look.icon}>{look.label}</StatusPill>;
}

function Countdown({ target, now }) {
  const tick = countdown(Date.parse(target.drop_at_utc), now);
  const past = tick.tier === "past";
  return (
    <span className="dn-brow-count">
      <span className="dn-brow-count-main" role={past ? undefined : "timer"} aria-live={past ? undefined : "off"}>
        {past ? target.status_label : tick.main}
      </span>
      <span className="dn-brow-count-sub">{past ? tick.sub : tick.tier === "hour" ? tick.sub : target.drop_label}</span>
    </span>
  );
}

function DropRow({ target, now, onOpen, onSkip, onEdit }) {
  const chips = [target.platform_name, target.speed_label].filter(Boolean);
  return (
    <SwipeRow label={target.restaurant_name}
      actions={[{ label: "Skip this drop", onAct: () => onSkip(target) }, { label: "Edit window", onAct: () => onEdit(target) }]}>
      <div className="dn-brow">
        <Pill status={target.status} />
        <span className="dn-brow-mid">
          <button type="button" className="dn-brow-name" onClick={() => onOpen(target)}>{target.restaurant_name}</button>
          <span className="dn-brow-line">{targetLine(target)}</span>
          {chips.length > 0 && <span className="dn-brow-chips">{chips.join(" · ")}</span>}
        </span>
        <Countdown target={target} now={now} />
      </div>
    </SwipeRow>
  );
}

function EditWindow({ target, onSave, onCancel }) {
  const [party, setParty] = useState(String(target.party));
  const [start, setStart] = useState(target.window_start);
  const [end, setEnd] = useState(target.window_end);
  const bad = start && end && start >= end;
  return (
    <form className="dn-editwin" onSubmit={(e) => { e.preventDefault(); if (!bad) onSave({ party: Number(party), window_start: start, window_end: end }); }}>
      <label><span>Party</span>
        <input type="number" min="1" max="20" inputMode="numeric" value={party} onChange={(e) => setParty(e.target.value)} required />
      </label>
      <label><span>From</span><input type="time" value={start} onChange={(e) => setStart(e.target.value)} required /></label>
      <label><span>To</span><input type="time" value={end} onChange={(e) => setEnd(e.target.value)} required /></label>
      {bad && <p className="dn-flag" role="alert">The window has to end after it starts.</p>}
      <div className="dn-editwin-actions">
        <button type="submit" className="btn" disabled={bad}>Save</button>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

function History({ open }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!open || data) return;
    api.boardHistory().then(setData).catch((e) => setError(e.message || String(e)));
  }, [open, data]);
  if (!open) return null;
  if (error) return <p className="dn-flag">⚠ {error}</p>;
  if (!data) return <Pending label="Loading the history" />;
  return (
    <div className="dn-history">
      {data.patterns.length > 0 && (
        <ul className="dn-history-patterns">
          {data.patterns.map((p) => <li key={p.restaurant_id}>{p.line}</li>)}
        </ul>
      )}
      {data.attempts.length === 0 ? (
        <p className="dn-tip">No attempts yet. Each Booked or Missed you say in Drop mode is kept here.</p>
      ) : (
        <ul className="dn-history-list">
          {data.attempts.map((a) => (
            <li key={a.id}>
              <Pill status={a.outcome === "booked" ? "booked" : a.notify_on ? "notify_on" : "missed"} />
              <span className="dn-history-name">{a.restaurant_name}</span>
              <span className="dn-history-when">
                {a.night_label ? `for ${a.night_label} · ` : ""}{a.drop_label}
                {a.booked_time ? ` · table at ${a.booked_time}` : ""}{a.gone_at ? ` · gone at ${a.gone_at}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function AirportBoard({ route, go, say }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [editing, setEditing] = useState(null);
  const [sheetUsed, setSheetUsed] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  // Drop modes put away by hand, so the automatic one does not reopen them.
  const [dismissed, setDismissed] = useState(() => new Set());
  const now = useNow();
  const params = paramsOf(route);
  const view = params.get("view") === "nights" ? "nights" : "drops";
  const winnableOnly = params.get("winnable") === "1";

  const load = useCallback(async () => {
    try {
      const sent = Date.now();
      const body = await api.board();
      noteServerTime(body.server_now, sent);
      setData(body);
      setError(null);
      setLiveDrop(body?.next || null);
    } catch (err) {
      setError(err.message || String(err));
    }
  }, []);

  useEffect(() => {
    load();
    const every = setInterval(load, 30000);
    return () => clearInterval(every);
  }, [load]);

  const setParam = (key, value) => {
    const next = paramsOf(route);
    if (value) next.set(key, value); else next.delete(key);
    go(hashFor(next));
  };

  const targets = useMemo(() => data?.targets || [], [data]);
  const asked = dropOf(route, targets);
  const auto = asked ? null : dueForDropMode(targets, now, dismissed, data?.drop_mode_lead_seconds);
  const open = asked || auto;

  const closeDropMode = () => {
    if (open) setDismissed((prev) => new Set(prev).add(open.key));
    setParam("drop", null);
  };

  const replace = (one) => {
    setData((prev) => prev && ({
      ...prev,
      targets: prev.targets.some((t) => t.key === one.key)
        ? prev.targets.map((t) => (t.key === one.key ? one : t)) : prev.targets,
    }));
  };

  const ref = (t) => ({ restaurant_id: t.restaurant_id, drop_at: t.drop_at });

  const outcome = async (t, payload) => {
    try {
      const out = await api.recordOutcome({ ...ref(t), ...payload });
      replace({ ...out.target, next_steps: out.next_steps?.length ? out.next_steps : out.target.next_steps });
      say?.(out.message);
      load();
      return out;
    } catch (err) {
      say?.(err.message || String(err), true);
      return null;
    }
  };

  const notify = async (t, on) => {
    try {
      const one = await api.setNotify({ ...ref(t), on });
      replace({ ...one, next_steps: t.next_steps });
      say?.(on ? "Notify on. The board shows it as watching." : "Notify off.");
    } catch (err) {
      say?.(err.message || String(err), true);
    }
  };

  const skip = async (t) => {
    // Optimistic, with Undo (CLAUDE.md rule 7).
    setData((prev) => prev && ({ ...prev, targets: prev.targets.filter((x) => x.key !== t.key),
      skipped: [...(prev.skipped || []), { ...t, skipped: true }] }));
    try {
      await api.editTarget({ ...ref(t), skipped: true });
      say?.(`Skipped ${t.restaurant_name}. Undo from Skipped below.`);
    } catch (err) {
      say?.(err.message || String(err), true);
      load();
    }
  };

  const unskip = async (t) => {
    setBusy(true);
    try {
      await api.editTarget({ ...ref(t), skipped: false });
      await load();
    } catch (err) {
      say?.(err.message || String(err), true);
    } finally {
      setBusy(false);
    }
  };

  const saveWindow = async (t, patch) => {
    const before = { party: t.party, window_start: t.window_start, window_end: t.window_end };
    setEditing(null);
    try {
      replace(await api.editTarget({ ...ref(t), ...patch }));
      say?.("Window saved.");
      load();
    } catch (err) {
      say?.(err.message || String(err), true);
      replace({ ...t, ...before });
    }
  };

  const edit = (t) => { setSheetUsed(true); setEditing(t); };

  if (error && !data) {
    return (
      <div className="dn-board">
        <p className="dn-flag">⚠ {error}</p>
        <button type="button" className="btn" onClick={load}>Try again</button>
      </div>
    );
  }
  if (!data) return <div className="dn-board"><Pending label="Loading the board" /></div>;

  const next = data.next;
  // The soonest release Launch can count down to: one with a booking page to go to.
  const launch = targets.find((t) => t.link?.url && !t.answered && t.status !== "booked" && Date.parse(t.drop_at_utc) > now);
  const groups = groupDrops(targets, now);
  const weeks = nightsByWeek(data.nights, winnableOnly);
  const byKey = Object.fromEntries(targets.map((t) => [t.key, t]));

  return (
    <div className="dn-board">
      <h1 className="dn-title">Drops</h1>
      {error && <p className="dn-flag">⚠ {error}</p>}

      {next ? (
        <button type="button" className="dn-nextdrop" onClick={() => setParam("drop", next.key)}>
          <span className="dn-nextdrop-top">
            <Pill status={next.status} />
            <span className="dn-nextdrop-name">{next.restaurant_name}</span>
          </span>
          <span className="dn-nextdrop-for">for {targetLine(next)}</span>
          <span className="dn-nextdrop-count" role="timer" aria-live="off">
            {countdown(Date.parse(next.drop_at_utc), now).main}
          </span>
        </button>
      ) : (
        <div className="dn-empty">
          No drops ahead. Star a restaurant or plan a night, and its next release shows up here.
        </div>
      )}

      {launch && <LaunchLink restaurantId={launch.restaurant_id} name={launch.restaurant_name} go={go} />}

      <p className="dn-board-metrics">
        <span>{data.metrics.date_nights_line}</span>
        <span>{data.metrics.tables_line}</span>
      </p>

      <FilterChips label="Show" value={view}
        options={[{ id: "drops", label: "Drops" }, { id: "nights", label: "Nights" }]}
        onChange={(v) => { if (v) setParam("view", v === "drops" ? null : v); }} />

      {view === "drops" ? (
        <div>
          {groups.length === 0 && <p className="dn-tip">Nothing on the board.</p>}
          {groups.map((g) => (
            <section key={g.id} aria-labelledby={`dn-g-${g.id}`} className="dn-drops-group">
              <h2 id={`dn-g-${g.id}`} className="dn-drops-head">{g.label}</h2>
              {g.targets.map((t) => (
                <DropRow key={t.key} target={t} now={now} onOpen={(x) => setParam("drop", x.key)} onSkip={skip} onEdit={edit} />
              ))}
            </section>
          ))}
          {data.unknown_rules?.length > 0 && (
            <section aria-labelledby="dn-g-rules" className="dn-drops-group">
              <h2 id="dn-g-rules" className="dn-drops-head">No alarm until the rule is known</h2>
              <ul className="dn-nightlist">
                {data.unknown_rules.map((r) => (
                  <li key={r.restaurant_id} className="dn-nightrow">
                    <span>{r.restaurant_name} · {r.problem}</span>
                    <Pill status="check_rule" />
                  </li>
                ))}
              </ul>
            </section>
          )}
          {data.skipped?.length > 0 && (
            <details className="dn-skipped">
              <summary>Skipped ({data.skipped.length})</summary>
              <ul>
                {data.skipped.map((t) => (
                  <li key={t.key}>
                    <span>{t.restaurant_name} · {targetLine(t)}</span>
                    <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => unskip(t)}>Undo skip</button>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      ) : (
        <div className="dn-nights">
          <button type="button" className="btn btn-ghost" aria-pressed={winnableOnly}
            onClick={() => setParam("winnable", winnableOnly ? null : "1")}>
            Winnable only
          </button>
          {weeks.length === 0 && <p className="dn-tip">{winnableOnly ? "No winnable nights." : "No nights on the board."}</p>}
          {weeks.map((w) => (
            <section key={w.id} aria-labelledby={`dn-w-${w.id}`}>
              <h2 id={`dn-w-${w.id}`} className="dn-drops-head">{w.label}</h2>
              <ul className="dn-nightlist">
                {w.nights.map((n) => (
                  <li key={n.date} className="dn-nightrow">
                    <span className="dn-nightrow-date">{n.label}</span>
                    <span className="dn-nightrow-count">
                      {n.booked ? <Pill status="booked" /> : `${n.winnable} winnable`}
                    </span>
                    <span>
                      <StatusPill tone={n.free ? "good" : "neutral"}>{n.free ? "Free" : "Busy"}</StatusPill>
                    </span>
                    <span className="dn-nightrow-names">
                      {n.targets.map((k) => byKey[k]?.restaurant_name).filter(Boolean).join(", ")}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}

      <details className="dn-history-fold" onToggle={(e) => setHistoryOpen(e.currentTarget.open)}>
        <summary>History</summary>
        <History open={historyOpen} />
      </details>

      {sheetUsed && (
        <Suspense fallback={null}>
          <Sheet open={Boolean(editing)} onClose={() => setEditing(null)} title="Edit window" titleId="dn-editwin-title"
            scope="section-dining" closeLabel="Close the window editor">
            {editing && <EditWindow target={editing} onSave={(patch) => saveWindow(editing, patch)} onCancel={() => setEditing(null)} />}
          </Sheet>
        </Suspense>
      )}

      {open && (
        // Keyed by the target: its night, time and question are its own, and a
        // switch to a same-minute backup answered for the first one's night (review, 2026-11-15).
        <DropMode key={open.key} target={open} backups={sameMinute(open, targets)} onClose={closeDropMode}
          onOutcome={outcome} onNotify={notify} onSwitch={(b) => setParam("drop", b.key)} />
      )}
    </div>
  );
}
