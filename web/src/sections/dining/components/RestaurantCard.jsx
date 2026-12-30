import React, { useState } from "react";
import { linkProps } from '../../../shared/links.js';
import { twelveHour } from '../../../shared/time.js';
import api from "../api.js";
import Votes, { voteKey } from "./Votes.jsx";
import { isPartner } from "../../../shared/viewer.js";
import { hasReleaseRule } from "../board.js";
import { budgetLine, useNightCosts } from "../costs.js";

/** "2026-11-06" as "Nov 6", read as a calendar day (not UTC midnight). */
function researchedDay(iso) {
  const [y, m, d] = String(iso || "").slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return "";
  return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

const SPEED_NAME = [
  "Gone in seconds",
  "Gone in minutes",
  "Holds a while",
  "Usually available",
];
const DOT_COLOR = {
  hot: "var(--brass)",
  ok: "var(--sage)",
  cold: "var(--ember)",
  "": "var(--bone-dim)",
};
const RESULTS = [
  ["open", "Open — prime slots there"],
  ["partial", "Partial — edges only"],
  ["gone", "Gone at 6:00–8:00pm"],
  ["sold_out", "Sold out entirely"],
  ["unknown", "Couldn't tell"],
];

export function SpeedMeter({ speed }) {
  if (speed === null || speed === undefined) return null;
  return (
    <div className="dn-speed">
      <div className="dn-pips">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className={`dn-pip${i <= 3 - speed ? ` on s${speed}` : ""}`} />
        ))}
      </div>
      <span>{SPEED_NAME[speed]}</span>
    </div>
  );
}

export function Sources({ restaurant: r }) {
  if (!r.sources && !r.researched_on) return null;
  return (
    <details className="dn-sources">
      <summary>
        Sources{r.researched_on ? ` · researched ${researchedDay(r.researched_on)}` : ""}
      </summary>
      {r.sources && (
        <ul>
          {r.sources.split("\n").map((line) => line.trim()).filter(Boolean).map((line, i) => (
            <li key={`${i}-${line.slice(0, 20)}`}>{twelveHour(line)}</li>
          ))}
        </ul>
      )}
    </details>
  );
}

/** Out to the booking page. The app never books. */
export function ReserveLink({ restaurant: r }) {
  if (!r.booking_url) return <span className="dn-nobook">No public booking page</span>;
  const label = r.platform ? `${r.link_verified ? "Reserve on" : "Search"} ${r.platform_name}` : "Open the booking page";
  return (
    <a className={`btn${r.link_verified ? " btn-accent" : ""}`} href={r.booking_url} {...linkProps(r.booking_url)}>
      {label} ↗
    </a>
  );
}

const MEAL_WORDS = { breakfast: "breakfast", brunch: "brunch", lunch: "lunch", dinner: "dinner" };

/** "Breakfast and lunch only, no dinner", or "Brunch, lunch and dinner"; nothing when nobody checked. */
export function mealsLine(r) {
  const meals = (r.meals || []).map((m) => MEAL_WORDS[m]).filter(Boolean);
  if (!meals.length) return "";
  const listed = meals.length > 1 ? `${meals.slice(0, -1).join(", ")} and ${meals[meals.length - 1]}` : meals[0];
  const said = listed.charAt(0).toUpperCase() + listed.slice(1);
  return r.daytime_only ? `${said} only, no dinner` : `Serves ${listed}`;
}

/** The meal a night is for: dinner, unless the place has none. */
function mealOf(r) {
  if (!r.daytime_only) return "Dinner";
  const meals = r.meals || [];
  return meals.includes("lunch") ? "Lunch" : meals.includes("brunch") ? "Brunch" : "Breakfast";
}

function WindowBar({ window: w, daysOut, meal = "Dinner" }) {
  if (w.state !== "upcoming" && w.state !== "open") return null;
  const isUp = w.state === "upcoming";
  const total = Math.max(daysOut, 1);
  const openPct = isUp
    ? Math.min(Math.max((w.lead_days / total) * 100, 4), 92)
    : 0;

  return (
    <div className="dn-bar">
      <div className="dn-track">
        <div
          className={`dn-fill${isUp ? "" : " ok"}`}
          style={{ width: isUp ? `${openPct}%` : "100%" }}
        />
        <div className="dn-mark" style={{ left: "0%" }}>
          <div className="dn-dot" />
          <span className="dn-mlabel up">Today</span>
        </div>
        {isUp && (
          <div className="dn-mark" style={{ left: `${openPct}%` }}>
            <div className="dn-dot brass" />
            <span className="dn-mlabel down on">Books open</span>
          </div>
        )}
        <div className="dn-mark" style={{ left: "100%" }}>
          <div className={`dn-dot ${isUp ? "" : "sage"}`} />
          <span className="dn-mlabel up">{meal}</span>
        </div>
      </div>
    </div>
  );
}

/**
 * One restaurant on one night: the verdict, the evidence behind it, and what
 * you can do about it — plan the night, ask the platform (Check now), or
 * record what you saw yourself. A live check replaces the estimated verdict
 * for a few hours; see core/availability.py for what it may and may not do.
 */
export default function RestaurantCard({
  row,
  daysOut,
  isOpen,
  onToggle,
  isPlanned,
  onPlan,
  onLogScan,
  onLiveCheck,
  onToggleStar,
  scansForNight = [],
  nightDate = null,
}) {
  const { restaurant: r, window: w, verdict: v } = row;
  const [logging, setLogging] = useState(false);
  const [result, setResult] = useState("open");
  const [detail, setDetail] = useState("");
  const [saving, setSaving] = useState(false);
  const [opportunities, setOpportunities] = useState(null);
  const [loadingNights, setLoadingNights] = useState(false);
  const [checking, setChecking] = useState(false);
  // What it usually costs here, against what's safe to spend (costs.js).
  const costs = useNightCosts();
  const budget = budgetLine(r, costs, nightDate);

  const alarmable = hasReleaseRule(r);

  const checkNow = async () => {
    setChecking(true);
    try {
      await onLiveCheck();
    } finally {
      setChecking(false);
    }
  };

  // "I want this one — when do I set an alarm?" The tracker answers
  // night-by-night; this is the same question from the other end.
  const loadNights = async () => {
    if (opportunities) {
      setOpportunities(null);
      return;
    }
    setLoadingNights(true);
    try {
      setOpportunities(await api.restaurantNights(r.id));
    } catch {
      setOpportunities({ message: "Couldn't load nights.", nights: [] });
    } finally {
      setLoadingNights(false);
    }
  };

  const priorScans = scansForNight.filter((s) => s.restaurant_id === r.id);

  const submitScan = async (event) => {
    event.preventDefault();
    setSaving(true);
    try {
      await onLogScan({ restaurant_id: r.id, result, detail: detail.trim() || null });
      setDetail("");
      setLogging(false);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={`dn-card ${v.cls}`}>
      <button
        type="button"
        className="dn-chead"
        onClick={onToggle}
        aria-expanded={isOpen}
      >
        <div className="dn-crow">
          <h4 className="dn-cname">{r.name}</h4>
          <span className="dn-cmeta">
            {/* Starred is visible while collapsed; the toggle itself lives in
                the actions below, since a button can't nest inside this one. */}
            {r.starred && <span className="dn-starred">★ </span>}
            {r.both_want && <span className="dn-both-tag">Both want · </span>}
            {r.price_tier}
            {r.michelin ? ` · ${r.michelin}` : ""}{r.platform ? ` · ${r.platform_name}` : ""}
          </span>
        </div>
        <p className="dn-cwhere">
          {r.neighborhood}, {r.borough} · {r.cuisine} · <b>{r.difficulty_name}</b>
        </p>
        <div className="dn-cverdict-row">
          <span className="dn-dot-status" style={{ background: DOT_COLOR[v.cls] }} />
          <span className="dn-cverdict-mini">
            {v.live && <span className="dn-live-tag">Live</span>}
            <b>{twelveHour(v.live ? v.head.replace(/^Live: /, "") : v.head)}</b>
          </span>
          <span className={`dn-cchev${isOpen ? " open" : ""}`}>›</span>
        </div>
      </button>

      {isOpen && (
        <div className="dn-cbody">
          {/* The meter shows the whole-night reputation, as the artifact did.
              When 6-8 PM scans disagree, the verdict above already reflects the
              scans and the ◆ line below says so — two different facts, shown
              as two different things. */}
          {r.drop_type !== "none" && <SpeedMeter speed={r.speed_tier} />}
          {r.speed_note && (
            <p className="dn-tip" style={{ marginTop: 4 }}>
              {twelveHour(r.speed_note)}.
            </p>
          )}
          <WindowBar window={w} daysOut={daysOut} meal={mealOf(r)} />
          {mealsLine(r) && <p className="dn-tip">{mealsLine(r)}.</p>}
          {v.sub && <p className="dn-tip">{twelveHour(v.sub)}</p>}
          {v.prime_override && <p className="dn-override">◆ {twelveHour(v.prime_override)}</p>}
          {r.tip && <p className="dn-tip">{twelveHour(r.tip)}</p>}
          {r.flag_note && <p className="dn-flag">⚠ {twelveHour(r.flag_note)}</p>}
          {/* The research jobs' evidence, one line per fact, and when a job
              last checked the row (Notion's Sources and Last researched,
              2026-11-06). Read-only here: research owns them. */}
          <Sources restaurant={r} />

          {priorScans.length > 0 && (
            <p className="dn-scanline">
              Checked this night:{" "}
              {priorScans.map((s, i) => (
                <span key={s.id}>
                  {i > 0 && " · "}
                  <b>{s.result}</b>
                  {s.checked_by === "live" ? " (live)" : ""}
                  {s.detail ? ` — ${twelveHour(s.detail)}` : ""}
                </span>
              ))}
            </p>
          )}

          {budget && <p className="dn-tip">{budget}</p>}

          <div className="dn-actions">
            <button
              type="button"
              className={`btn${isPlanned ? " btn-primary" : ""}`}
              onClick={onPlan}
            >
              {isPlanned ? "✓ Planned" : "Plan this night"}
            </button>
            <ReserveLink restaurant={r} />
            {r.live_check && onLiveCheck && (
              <button type="button" className="btn btn-accent" onClick={checkNow} disabled={checking}
                title={`Ask ${r.platform_name} what is open this night — read-only, never books`}>
                {checking ? `Asking ${r.platform_name}…` : "Check now"}
              </button>
            )}
            <button
              type="button"
              className="btn"
              onClick={() => setLogging((prev) => !prev)}
            >
              {logging ? "Cancel" : "Log a check"}
            </button>
            <button type="button" className="btn" onClick={loadNights} disabled={loadingNights}>
              {loadingNights
                ? "Checking…"
                : opportunities
                ? "Hide other nights"
                : "When can I get this?"}
            </button>
            <button
              type="button"
              className={`btn${r.starred ? " btn-accent" : ""}`}
              onClick={() => onToggleStar(r)}
              title={
                !alarmable
                  ? "When it releases its tables is not on file, so there is no alarm to set"
                  : isPartner()
                  ? r.starred
                    ? "Your star: a push on your phone when this one's books open"
                    : "Star it for a push on your phone when its books open"
                  : r.starred
                  ? "You get a calendar alarm when this one's books open"
                  : "Get a calendar alarm when this one's books open"
              }
            >
              {alarmable
                ? r.starred ? "★ Alarm on" : "☆ Alarm me"
                : r.starred ? "★ Starred, no alarm" : "☆ Star"}
            </button>
          </div>

          <Votes key={voteKey(r)} restaurant={r} />

          {opportunities && (
            <div className="dn-preview">
              <p className="head">{opportunities.message}</p>
              {opportunities.nights.map((night) => (
                <p className="row" key={night.date}>
                  <b>{night.date_label}</b> — {night.verdict_head}
                  {night.already_planned ? " · already planned" : ""}
                  {night.block_type === "maybe" ? ` · ${night.block_label}` : ""}
                </p>
              ))}
            </div>
          )}

          {logging && (
            <form className="dn-form" onSubmit={submitScan}>
              <div className="dn-field">
                <label className="dn-label" htmlFor={`result-${r.id}`}>
                  What you saw at 6:00–8:00pm
                </label>
                <select
                  id={`result-${r.id}`}
                  className="dn-select"
                  value={result}
                  onChange={(e) => setResult(e.target.value)}
                >
                  {RESULTS.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
              <input
                autoComplete="off"
                className="dn-input grow"
                placeholder="Raw slot times, e.g. 6:15, 9:30 only"
                value={detail}
                onChange={(e) => setDetail(e.target.value)}
              />
              <button type="submit" className="btn btn-primary" disabled={saving}>
                {saving ? "Saving…" : "Save check"}
              </button>
            </form>
          )}
        </div>
      )}
    </div>
  );
}
