import React, { useCallback, useEffect, useRef, useState } from "react";
import api from "../api.js";
import { shortMoment, twelveHour } from "../../../shared/time.js";
import { dining } from "../../../shared/api.js";
import { useBackOnline } from "../../../shared/store/status.js";
import { isPartner } from "../../../shared/viewer.js";

/**
 * New/recently-opened restaurants, surfaced from news search — never added to
 * the tracker automatically. Approve routes through the ordinary
 * add-restaurant form (pre-filled), Dismiss is permanent, Snooze hides it for
 * a while in case "not now" really means "ask again once it's actually open."
 *
 * Sources are news search only — see app/routers/discoveries.py's module
 * docstring for why this never touches Resy/OpenTable/Tock.
 */

const TIER_LABELS = {
  greenpoint: "Greenpoint",
  brooklyn: "Rest of Brooklyn",
  manhattan: "Manhattan",
  direct: "Curated Sources",
  pages: "From Opening Lists",
};
// Every tier a row's priority_tier can hold must appear here — a value with
// no section renders nowhere at all, silently.
const TIER_ORDER = ["greenpoint", "brooklyn", "manhattan", "direct", "pages"];

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

function parseDay(value) {
  if (!value) return null;
  const parsed = new Date(value + "T00:00:00");
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function startOfToday() {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return today;
}

// Days until (positive) or since (negative) the opening, or null when the
// row has no usable date. Recomputed at render time, so a card drifts from
// "opens in 4 days" to "opened 4 days ago" on its own as time passes.
function daysUntilOpening(openingDate) {
  const opens = parseDay(openingDate);
  if (opens === null) return null;
  return Math.round((opens - startOfToday()) / 86400000);
}

// A month- or year-precision date is an interval, and it's stored as that
// interval's *first* day. Asking "has this happened yet" against that stored
// value makes a "June 2026" opening look past from June 1st onward, and a
// bare "2026" look seven months past by August. Everything that needs a
// past/future answer asks here instead, and gets "unknown" while today sits
// inside the interval.
function openingStandingFor(row) {
  const start = parseDay(row.opening_date);
  if (start === null) return "none";

  let end = start;
  if (row.opening_date_precision === "month") {
    end = new Date(start.getFullYear(), start.getMonth() + 1, 0);
  } else if (row.opening_date_precision === "year") {
    end = new Date(start.getFullYear(), 11, 31);
  }

  const today = startOfToday();
  if (start > today) return "future";
  if (end < today) return "past";
  return "underway"; // somewhere inside a vague interval — genuinely unknown
}

// What the date is actually worth. Kept in step with PRECISION_RANK in
// app/services/discoveries.py.
function dateConfidence(row) {
  if (!row.opening_date) return null;
  if (row.opening_date_precision === "stated") return "Confirmed";
  if (row.opening_date_precision === "inferred") return "Assumed";
  return "Estimated"; // relative, month, year, or a legacy row's unknown basis
}

// Whether anything has gone looking for this row's date yet, and how hard —
// so a stubborn entry reads as stubborn rather than as simply wrong. Only
// shown where there's genuinely something outstanding: a confirmed date has
// nothing left to chase.
function describeResearch(row) {
  const settled = row.opening_date_precision === "stated" || row.opening_date_precision === "relative";
  if (settled) return null;
  const n = row.research_attempts || 0;
  if (n === 0) return "not yet checked";
  if (n === 1) return "checked once, no date confirmed";
  return `checked ${n}×, no date confirmed`;
}

function describeVagueDate(row) {
  const start = parseDay(row.opening_date);
  if (start === null) return null;
  if (row.opening_date_precision === "year") return String(start.getFullYear());
  return `${MONTHS[start.getMonth()]} ${start.getFullYear()}`;
}

// How old a dateless "opening soon" claim is allowed to get before it stops
// being treated as upcoming. An announcement is a snapshot of when it was
// written: "will open next month", read five months later, describes
// something that has almost certainly already opened. Kept in step with the
// backend's discovery_recheck_after_days, which is when it starts actively
// searching for what happened.
const STALE_ANNOUNCEMENT_DAYS = 45;

// Days since the article behind this row was published, or null when we
// never captured one (rows predating that column).
function daysSincePublished(row) {
  if (!row.source_published_at) return null;
  const published = new Date(row.source_published_at + "T00:00:00");
  if (Number.isNaN(published.getTime())) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((today - published) / 86400000);
}

// True when this row's "opening soon" rests on information old enough that
// we can no longer claim it's upcoming — we don't know that it opened, only
// that we can't keep saying it hasn't.
function isStaleAnnouncement(row) {
  if (row.opening_status !== "opening_soon") return false;
  if (row.opening_date) return false; // a real date speaks for itself
  const age = daysSincePublished(row);
  return age !== null && age > STALE_ANNOUNCEMENT_DAYS;
}

function describeMonthsAgo(days) {
  const months = Math.max(1, Math.round(days / 30.44));
  return months === 1 ? "about a month ago" : `about ${months} months ago`;
}

// No age limit excludes a discovery from the queue (only the backend's
// look-ahead cutoff on far-future announcements does that) — this just
// labels how old the opening is so "5 months ago" and "this week" don't look
// identical. Falls back to the article's own stated status when there's no
// date to compute from at all.
function describeOpening(row) {
  const days = daysUntilOpening(row.opening_date);
  if (days === null) {
    if (isStaleAnnouncement(row)) {
      // State the fact — when it was announced — rather than guessing at a
      // conclusion. "Opens soon" would be an outright lie by now; "opened"
      // would be an assumption nothing here supports.
      return `Announced ${describeMonthsAgo(daysSincePublished(row))}, may already be open`;
    }
    if (row.opening_status === "opening_soon") return "Opens soon";
    if (row.opening_status === "already_open") return "Open now";
    return null;
  }

  // A date we only know to the month or year gets said that way. The stored
  // day is a placeholder, and counting days from it ("opens in 5 days")
  // would invent a precision the source never had.
  const precision = row.opening_date_precision;
  if (precision === "month" || precision === "year") {
    const span = describeVagueDate(row);
    const standing = openingStandingFor(row);
    if (standing === "future") return `Opens sometime in ${span}`;
    if (standing === "past") return `Opened sometime in ${span}`;
    return `Opening sometime in ${span}`; // today is inside the span
  }

  // The article's publish date standing in for an opening date: report what
  // was actually observed, not a day nobody claimed.
  if (precision === "inferred") {
    const when = parseDay(row.opening_date);
    return `Reported open as of ${MONTHS[when.getMonth()].slice(0, 3)} ${when.getDate()}`;
  }

  if (days > 1) return days < 14 ? `Opens in ${days} days` : "Opens within the month";
  if (days === 1) return "Opens tomorrow";
  if (days === 0) return "Opens today";

  const ago = -days;
  if (ago === 1) return "Opened yesterday";
  if (ago < 14) return `Opened ${ago} days ago`;
  const months = Math.max(1, Math.round(ago / 30.44));
  return months === 1 ? "Opened about a month ago" : `Opened about ${months} months ago`;
}

function openingBadge(row) {
  const standing = openingStandingFor(row);
  if (standing === "none") {
    if (isStaleAnnouncement(row)) return null;
    return row.opening_status === "opening_soon" ? { label: "Opens soon", cls: "soon" } : null;
  }
  // A vague date straddling today can't claim either pill.
  if (standing === "underway") return null;
  if (standing === "future") return { label: "Opens soon", cls: "soon" };
  // "Just opened" is a claim about a specific recent day. An inferred date
  // is only the day an article ran, so it hasn't earned that pill.
  if (row.opening_date_precision === "inferred") return null;
  return daysUntilOpening(row.opening_date) >= -30 ? { label: "Just opened", cls: "just" } : null;
}

// Section ordering: what you can still get ahead of comes first (soonest
// opening on top), then what's already open (newest first), then the
// dateless unknowns. "Latest and greatest" reads top-down.
function openingSortKey(row) {
  const standing = openingStandingFor(row);
  const days = daysUntilOpening(row.opening_date);
  if (standing === "future") return [0, days];
  if (standing === "none" && row.opening_status === "opening_soon" && !isStaleAnnouncement(row)) {
    return [1, 0];
  }
  if (standing === "past") return [2, -days];
  return [3, 0]; // no date, or a vague one straddling today
}

function compareOpenings(a, b) {
  const ka = openingSortKey(a);
  const kb = openingSortKey(b);
  return ka[0] - kb[0] || ka[1] - kb[1];
}

// Same shape as openingSortKey's buckets, surfaced as their own sub-headers
// within a tier section rather than just an invisible sort order. "Recently
// opened" matches the card badge's own 30-day "Just opened" window, so the
// two stay consistent with each other.
const RECENCY_BUCKETS = [
  { key: "soon", label: "Opening Soon" },
  { key: "recent", label: "Recently Opened" },
  { key: "older", label: "Opened a While Ago" },
  { key: "unknown", label: "Timing Unknown" },
];

function recencyBucketKey(row) {
  const standing = openingStandingFor(row);
  if (standing === "future") return "soon";
  // A stale announcement falls through to "unknown" — we genuinely don't
  // know whether it opened, and claiming either way would be a guess. So
  // does a vague date whose span contains today.
  if (standing === "none" && row.opening_status === "opening_soon" && !isStaleAnnouncement(row)) {
    return "soon";
  }
  if (standing === "past") {
    return daysUntilOpening(row.opening_date) >= -30 ? "recent" : "older";
  }
  return "unknown";
}

function bucketizeByRecency(items) {
  return RECENCY_BUCKETS.map((bucket) => ({
    ...bucket,
    items: items.filter((row) => recencyBucketKey(row) === bucket.key),
  })).filter((bucket) => bucket.items.length > 0);
}

function DiscoveryRow({ row, expanded, onToggle, onApprove, onDismiss, onSnooze, onResearch, busy }) {
  const opening = describeOpening(row);
  const badge = openingBadge(row);
  const confidence = dateConfidence(row);
  const research = describeResearch(row);

  // Approve and Dismiss sit on the collapsed row on purpose. Those are the two
  // verdicts most rows get, and needing to expand first would put a click in
  // front of every single decision in a queue whose whole job is deciding.
  // Snooze, Research and the source link are for the ones you stop to think
  // about, so they live in the detail.
  return (
    <div className={`dn-drow${expanded ? " open" : ""}`}>
      <div className="dn-drow-main">
        <button
          type="button"
          className="dn-drow-toggle"
          aria-expanded={expanded}
          onClick={onToggle}
        >
          <span className="dn-drow-caret" aria-hidden="true">{expanded ? "▾" : "▸"}</span>
          <span className="dn-drow-text">
            <span className="dn-drow-name">
              {row.name}
              {badge && <span className={`dn-badge ${badge.cls}`}>{badge.label}</span>}
            </span>
            <span className="dn-drow-meta">
              {[row.neighborhood, row.borough].filter(Boolean).join(", ")}
              {row.cuisine ? ` · ${row.cuisine}` : ""}
              {opening ? ` · ${opening}` : ""}
              {confidence && <span className="dn-conf"> ({confidence.toLowerCase()})</span>}
              {research && <span className="dn-conf"> · {research}</span>}
              {row.times_seen > 1 ? ` · ${row.times_seen} mentions` : ""}
            </span>
          </span>
        </button>
        {/* Discoveries' decisions are his (2026-11-13): approving adds a restaurant, and a check or
            research spends his model budget. She reads them. */}
        {!isPartner() && (
        <span className="dn-drow-acts">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onApprove(row)}>
            Approve
          </button>
          <button type="button" className="btn btn-danger" disabled={busy} onClick={() => onDismiss(row)}>
            Dismiss
          </button>
        </span>
        )}
      </div>

      {expanded && (
        <div className="dn-drow-detail">
          {row.summary && <p className="dn-tip">{twelveHour(row.summary)}</p>}
          {row.buzz_note && <p className="dn-buzz">“{row.buzz_note}”</p>}
          <div className="dn-actions">
            {!isPartner() && (
              <button type="button" className="btn" disabled={busy} onClick={() => onSnooze(row)}>
                Snooze
              </button>
            )}
            {/* Only where there's something outstanding — a confirmed date has
                nothing left to look for. */}
            {research && !isPartner() && (
              <button type="button" className="btn" disabled={busy} onClick={() => onResearch(row)}>
                Research
              </button>
            )}
            {row.source_url && (
              <a className="btn" href={row.source_url} target="_blank" rel="noopener noreferrer">
                Source ↗
              </a>
            )}
            {row.source_name && <span className="dn-cmeta">{row.source_name}</span>}
          </div>
        </div>
      )}
    </div>
  );
}

// Which timing buckets are open when you arrive. "Opened a while ago" is the
// biggest and the least actionable — 14 of Greenpoint's 19 on the day this was
// written — so it starts folded and says how many it is hiding. Nothing is
// removed; the scroll is.
const OPEN_BY_DEFAULT = new Set(["soon", "recent"]);

export default function DiscoveriesScreen({ onClose, say }) {
  const [rows, setRows] = useState([]);
  const [status, setStatus] = useState(null);
  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState(null);
  const [busyId, setBusyId] = useState(null);
  const [runResult, setRunResult] = useState(null);
  const [undo, setUndo] = useState(null); // { id, name } — a just-dismissed row, briefly reversible
  const [tierFilter, setTierFilter] = useState(null);     // null = every tier
  const [timingFilter, setTimingFilter] = useState(null); // null = every bucket
  const [expandedIds, setExpandedIds] = useState(() => new Set());
  const [openBuckets, setOpenBuckets] = useState(() => new Set());
  const pollRef = useRef(null);
  const undoTimerRef = useRef(null);

  // Nothing else stops this if the screen unmounts mid-run.
  useEffect(() => {
    return () => {
      clearInterval(pollRef.current);
      clearTimeout(undoTimerRef.current);
    };
  }, []);

  const load = useCallback(async () => {
    try {
      const [discoveries, discoveryStatus] = await Promise.all([
        api.discoveries(),
        api.discoveryStatus(),
      ]);
      setRows(discoveries);
      setStatus(discoveryStatus);
    } catch (error) {
      say(error.message || String(error), true);
    }
  }, [say]);

  useEffect(() => {
    load();
  }, [load]);
  useBackOnline(load, [dining.url("/discoveries"), dining.url("/discoveries/status")]);

  // How long to keep asking. The pipeline is several tiers of web search and
  // model extraction, so minutes is normal — but a poll that never gives up
  // would sit on a phone for ever if the run were somehow lost. Twenty
  // minutes, then it says where to look instead.
  const POLL_MS = 1000;
  const POLL_LIMIT = 20 * 60;

  const finish = useCallback(async (state) => {
    setProgress(null);
    setRunning(false);
    if (state?.error) {
      say(state.error, true);
      return;
    }
    const result = state?.result;
    if (result) {
      setRunResult(result);
      // result.message is short when things go well ("3 new discoveries
      // found") but is every tier's full error joined together when they
      // don't — fine for the ⚠ panel below, which has room to lay it out
      // one line per tier, but unreadable stuffed into a toast. The toast
      // only ever gets the short version; failure detail lives in the panel.
      say(result.ok ? result.message : "Check failed — see the note below for why.", !result.ok);
    }
    await load();
  }, [load, say]);

  const runNow = async () => {
    setRunning(true);
    setRunResult(null);
    setProgress(null);

    // POST /run starts the pipeline and returns at once — it used to block for
    // the whole thing, which Cloudflare cut off at 100 seconds while the run
    // carried on succeeding. So this poll is no longer just for showing the
    // tier: it is how the answer arrives at all.
    try {
      await api.runDiscoveries();
    } catch (error) {
      setRunning(false);
      say(error.message || String(error), true);
      return;
    }

    let left = POLL_LIMIT;
    let stopped = false;
    const stop = () => {
      stopped = true;
      clearInterval(pollRef.current);
      pollRef.current = null;
    };

    const poll = async () => {
      if (stopped) return;
      left -= 1;
      if (left <= 0) {
        stop();
        setProgress(null);
        setRunning(false);
        say("Still running. It carries on without this screen — reopen it to see how it went.", true);
        return;
      }
      try {
        const p = await api.discoveryProgress();
        // Re-checked after the await: a poll already in flight when the run
        // finished would otherwise report progress over the top of the result.
        if (stopped) return;
        if (p.running) {
          setProgress(p);
        } else {
          stop();
          await finish(p);
        }
      } catch {
        // A missed poll isn't worth surfacing — the next tick tries again.
      }
    };

    // The interval is created *before* the first poll. The other order looks
    // identical and leaks: `poll` is async, so a run that is already finished
    // calls `stop()` while `pollRef.current` still holds the previous run's
    // timer — clearing nothing — and then the interval below is assigned and
    // never cleared. Caught by a test asserting the poll count stops climbing.
    pollRef.current = setInterval(poll, POLL_MS);
    poll();
  };

  const approve = async (row) => {
    // Hands off to the ordinary add-restaurant form, pre-filled. Nothing is
    // marked approved here — that only happens once the restaurant is
    // actually saved (see AdminScreen's mount effect), so canceling that
    // form leaves this discovery exactly as it was.
    window.location.hash = "#admin?discovery=" + row.id;
  };

  const dismiss = async (row) => {
    setBusyId(row.id);
    try {
      await api.dismissDiscovery(row.id);
      await load();
      // The row itself isn't gone — dismiss only marks it, see
      // app/routers/discoveries.py — so a misclick has a short, real way
      // back rather than being unrecoverable from the UI.
      clearTimeout(undoTimerRef.current);
      setUndo({ id: row.id, name: row.name });
      undoTimerRef.current = setTimeout(() => setUndo(null), 8000);
    } catch (error) {
      say(error.message || String(error), true);
    } finally {
      setBusyId(null);
    }
  };

  const undoDismiss = async () => {
    if (!undo) return;
    clearTimeout(undoTimerRef.current);
    const { id, name } = undo;
    setUndo(null);
    try {
      await api.restoreDiscovery(id);
      say(`Restored ${name}.`);
      await load();
    } catch (error) {
      say(error.message || String(error), true);
    }
  };

  const snooze = async (row) => {
    setBusyId(row.id);
    try {
      await api.snoozeDiscovery(row.id);
      say(`Snoozed ${row.name}.`);
      await load();
    } catch (error) {
      say(error.message || String(error), true);
    } finally {
      setBusyId(null);
    }
  };

  const research = async (row) => {
    setBusyId(row.id);
    // Several searches plus a provider call, so this is a slow one — say so
    // rather than leaving a dead-looking button for ten-odd seconds.
    say(`Researching ${row.name}…`);
    try {
      const updated = await api.researchDiscovery(row.id);
      const found = updated.opening_date && updated.opening_date !== row.opening_date;
      say(
        found
          ? `Found an opening date for ${row.name}.`
          : `No date found for ${row.name} — it'll keep trying on its own.`
      );
      await load();
    } catch (error) {
      say(error.message || String(error), true);
    } finally {
      setBusyId(null);
    }
  };

  const toggleExpanded = (id) => {
    setExpandedIds((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  };

  // Keyed by tier *and* bucket. Keying on the bucket alone made one click on
  // Greenpoint's "Opened a while ago" expand Brooklyn's and Manhattan's too —
  // 5 rows became 37, which is the opposite of what a collapse control is for.
  const bucketKey = (tier, bucket) => `${tier}:${bucket}`;

  const isBucketOpen = (tier, bucket) => (
    openBuckets.has(bucketKey(tier, bucket))
    || (!openBuckets.has(`!${bucketKey(tier, bucket)}`) && OPEN_BY_DEFAULT.has(bucket))
  );

  const toggleBucket = (tier, bucket) => {
    const key = bucketKey(tier, bucket);
    setOpenBuckets((current) => {
      const next = new Set(current);
      if (isBucketOpen(tier, bucket)) {
        // Closing something open by default needs a marker of its own — an
        // absent key means "use the default", which for these is open.
        next.delete(key);
        next.add(`!${key}`);
      } else {
        next.delete(`!${key}`);
        next.add(key);
      }
      return next;
    });
  };

  // Counts come from the whole set, not the filtered view — a tab reading
  // "Brooklyn 8" has to keep saying 8 while you are looking at Greenpoint, or
  // the tabs stop being a map of what is there.
  const tierCounts = TIER_ORDER.map((tier) => ({
    tier,
    label: TIER_LABELS[tier],
    count: rows.filter((row) => row.priority_tier === tier).length,
  })).filter((t) => t.count > 0);

  const timingCounts = RECENCY_BUCKETS.map((bucket) => ({
    ...bucket,
    count: rows.filter(
      (row) => (!tierFilter || row.priority_tier === tierFilter)
        && recencyBucketKey(row) === bucket.key,
    ).length,
  })).filter((b) => b.count > 0);

  const visible = rows.filter(
    (row) => (!tierFilter || row.priority_tier === tierFilter)
      && (!timingFilter || recencyBucketKey(row) === timingFilter),
  );

  const byTier = TIER_ORDER.map((tier) => {
    const items = visible.filter((row) => row.priority_tier === tier).sort(compareOpenings);
    return {
      tier,
      label: TIER_LABELS[tier],
      count: items.length,
      buckets: bucketizeByRecency(items),
    };
  }).filter((group) => group.count > 0);

  return (
    <div className="dn-root">
      <div className="dn-topbar">
        <p className="dn-eyebrow">Date Night</p>
        <button
          type="button"
          className="dn-manage"
          onClick={onClose}
          style={{ background: "none", border: "none", cursor: "pointer" }}
        >
          ‹ Back to the tracker
        </button>
      </div>
      <h1 className="dn-title">Discoveries</h1>
      <p className="dn-sub">
        New and recently-opened restaurants, found by searching the news — never added to the
        tracker automatically. Greenpoint first, then the rest of Brooklyn, then Manhattan.
      </p>

      <div className="dn-statusbar" style={{ marginBottom: 20 }}>
        <span
          className={`dn-dot-live ${running ? "busy" : status && status.enabled ? "on" : "off"}`}
        />
        <span className="grow">
          {running
            ? progress
              ? `Checking ${TIER_LABELS[progress.tier] || progress.tier}… (${progress.tier_index} of ${progress.tier_total}) · ${Math.round(progress.elapsed_seconds)}s`
              : "Starting…"
            : status
              ? status.last_run_message
                ? (
                  <>
                    {status.last_run_message}
                    {status.last_run_at
                      ? " · last checked " + shortMoment(status.last_run_at)
                      : ""}
                    {status.last_run_filtered && (
                      <span className="dn-filtered"> · filtered {status.last_run_filtered}</span>
                    )}
                  </>
                )
                : "Never checked yet."
              : "Loading…"}
        </span>
        {!isPartner() && (
          <button type="button" className="btn" onClick={runNow} disabled={running}>
            {running ? "Checking…" : "Check now"}
          </button>
        )}
      </div>

      {undo && (
        <div className="dn-undo" style={{ marginBottom: 18 }}>
          <span>Dismissed {undo.name}.</span>
          <button type="button" className="btn" onClick={undoDismiss}>
            Undo
          </button>
        </div>
      )}

      {runResult && runResult.errors.length > 0 && (
        <div style={{ marginBottom: 18 }}>
          {runResult.errors.map((err, i) => (
            <p className="dn-flag" key={i} style={{ margin: i === 0 ? "6px 0 0" : "4px 0 0" }}>
              ⚠ {err}
            </p>
          ))}
        </div>
      )}

      {rows.length > 0 && (
        <div className="dn-filters">
          <div className="dn-tabs" role="tablist" aria-label="Area">
            <button
              type="button"
              role="tab"
              aria-selected={tierFilter === null}
              className={`dn-tab${tierFilter === null ? " on" : ""}`}
              onClick={() => setTierFilter(null)}
            >
              All <span className="ct">{rows.length}</span>
            </button>
            {tierCounts.map((t) => (
              <button
                key={t.tier}
                type="button"
                role="tab"
                aria-selected={tierFilter === t.tier}
                className={`dn-tab${tierFilter === t.tier ? " on" : ""}`}
                onClick={() => setTierFilter(tierFilter === t.tier ? null : t.tier)}
              >
                {t.label} <span className="ct">{t.count}</span>
              </button>
            ))}
          </div>
          <div className="dn-chips" role="group" aria-label="Timing">
            {timingCounts.map((b) => (
              <button
                key={b.key}
                type="button"
                aria-pressed={timingFilter === b.key}
                className={`dn-chip${timingFilter === b.key ? " on" : ""}`}
                onClick={() => setTimingFilter(timingFilter === b.key ? null : b.key)}
              >
                {b.label} <span className="ct">{b.count}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {rows.length > 0 && byTier.length === 0 && (
        <div className="dn-empty">
          Nothing matches those filters.{" "}
          <button
            type="button"
            className="btn"
            onClick={() => { setTierFilter(null); setTimingFilter(null); }}
          >
            Clear them
          </button>
          .
        </div>
      )}

      {rows.length === 0 && (
        <div className="dn-empty">
          Nothing in the queue. Press "Check now" to search
          {status && status.enabled
            ? `, or wait for the next scheduled check (daily around ${status.scheduled_hour}:00).`
            : ", or wait for the next scheduled check once that's turned on."}
        </div>
      )}

      {/* Every bucket folded means the triage worked: nothing here is waiting
          on a decision. But the screen for that was a single closed triangle
          and otherwise blank, which reads as a broken page rather than a clear
          queue — on a phone it was the whole viewport. Say it instead. */}
      {byTier.length > 0
        && byTier.every((group) => group.buckets.every(
          (bucket) => !(timingFilter === bucket.key
            || isBucketOpen(group.tier, bucket.key))))
        && (
          <div className="dn-empty">
            Nothing needs a decision right now. What is left is folded below —
            open a heading to look through it.
          </div>
        )}

      {byTier.map((group) => (
        <div className="dn-bucket" key={group.tier}>
          {/* The tier header is redundant when a tab has already narrowed to
              one — it would just restate the selected tab. */}
          {!tierFilter && (
            <div className="dn-bhead" style={{ cursor: "default" }}>
              <span>{group.label}</span>
              <span className="ct">{group.count}</span>
              <span className="rule" />
            </div>
          )}
          {group.buckets.map((bucket) => {
            // A timing chip means "show me only this", so honor it rather than
            // making the reader expand the thing they just asked for.
            const open = timingFilter === bucket.key || isBucketOpen(group.tier, bucket.key);
            // The old layout skipped the sub-header when a tier had only one
            // kind of timing, on the grounds that it repeated the obvious. That
            // is still true for a bucket which is open anyway — but skipping the
            // header for a folded one skips the control that unfolds it, so
            // filtering to an area whose only rows are old dumped all of them
            // expanded. Header-free only where there is nothing to unfold.
            const single = group.buckets.length === 1 && OPEN_BY_DEFAULT.has(bucket.key);
            return (
              <React.Fragment key={bucket.key}>
                {!single && (
                  <button
                    type="button"
                    className={`dn-subhead toggle${open ? " open" : ""}`}
                    aria-expanded={open}
                    onClick={() => toggleBucket(group.tier, bucket.key)}
                  >
                    <span className="dn-drow-caret" aria-hidden="true">{open ? "▾" : "▸"}</span>
                    <span>{bucket.label}</span>
                    <span className="ct">{bucket.items.length}</span>
                  </button>
                )}
                {(open || single) && bucket.items.map((row) => (
                  <DiscoveryRow
                    key={row.id}
                    row={row}
                    expanded={expandedIds.has(row.id)}
                    onToggle={() => toggleExpanded(row.id)}
                    onApprove={approve}
                    onDismiss={dismiss}
                    onSnooze={snooze}
                    onResearch={research}
                    busy={busyId === row.id}
                  />
                ))}
              </React.Fragment>
            );
          })}
        </div>
      ))}
    </div>
  );
}
