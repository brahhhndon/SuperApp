import React, { lazy, Suspense, useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import api from "../api.js";
import CalendarSettings from "./CalendarSettings.jsx";
import MeasureAll from "./MeasureAll.jsx";
import PlaceCard from "./PlaceCard.jsx";
import Votes, { voteKey } from "./Votes.jsx";
import FilterChips from "../../../shared/FilterChips.jsx";
import SavedSearches from "../../../shared/SavedSearches.jsx";
import WordsHint from "../../../shared/WordsHint.jsx";
import Fold from "../../../shared/Fold.jsx";
import { twelve } from "../../../shared/time.js";
import {
  DAYS, EMPTY, MEALS, OCCASIONS, OCCASION_LABEL, PRICES, SORTS,
  bookingOptions, cuisineOptions, describe, isFiltered, matches, mealOptions, michelinOptions, moreSummary, nameFor,
  neighborhoodOptions, readFilters, readOpen, savable, sortRows, understand, writeFilters,
} from "../find.js";
import { dining } from "../../../shared/api.js";
import { useBackOnline } from "../../../shared/store/status.js";
import { isPartner } from "../../../shared/viewer.js";
import { useBusy } from "../../../shared/useBusy.js";
import { hasReleaseRule } from "../board.js";
import { addedDraft, adding, changedFields, drafts, keepDraft, recallDraft, savedDraft } from "../drafts.js";
import { rowId, useOpenPlace } from "../useOpenPlace.js";

const Sheet = lazy(() => import("../../../shared/Sheet.jsx"));

const DIFFICULTIES = [
  ["", "—"],
  ["very_hard", "Very hard"],
  ["hard", "Hard"],
  ["medium", "Medium"],
  ["easy", "Easy"],
];
const PLATFORMS = [
  ["", "—"],
  ["resy", "Resy"],
  ["opentable", "OpenTable"],
  ["tock", "Tock"],
  ["sevenrooms", "SevenRooms"],
];
const DROP_TYPES = [
  ["", "—"],
  ["rolling", "Rolling — N days ahead"],
  ["monthly_1", "Monthly — 1st of the month before"],
  ["monthly_15", "Monthly — 15th of the month before"],
  ["none", "Guest list only"],
];
const SPEEDS = [
  ["", "No rating"],
  ["0", "0 · Gone in seconds"],
  ["1", "1 · Gone in minutes"],
  ["2", "2 · Holds a while"],
  ["3", "3 · Usually available"],
];
// Sunday-first, matching the open_days convention carried over from the JS.
const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

// Nothing is guessed: a release rule, platform or price nobody gave used to be
// saved as if it were known (30 days at 9:00am on Resy, 2026-12-29).
const BLANK = {
  name: "",
  neighborhood: "",
  borough: "",
  cuisine: "",
  price_tier: "",
  michelin: "",
  difficulty: "",
  platform: "",
  drop_type: "",
  days_out: "",
  drop_hour: "",
  drop_minute: 0,
  open_days: null,
  meals: null,
  speed_tier: null,
  prime_speed_tier: null,
  speed_note: "",
  booking_url: "",
  link_verified: false,
  starred: false,
  closed: false,
  tip: "",
  flag_note: "",
  open_dates: "",
};

const numberOrNull = (value) => (value === "" || value === null ? null : Number(value));

function Field({ label, children }) {
  return (
    <label className="dn-field">
      <span className="dn-label">{label}</span>
      {children}
    </label>
  );
}

/**
 * The drop fields are where a typo produces a plausible wrong answer — a
 * 30-day window on a six-day restaurant reads fine and sets your alarm three
 * weeks early. This shows what the numbers actually mean, live, from the same
 * server-side logic the rest of the app uses.
 */
function WindowPreview({ draft }) {
  const [preview, setPreview] = useState(null);

  const key = [
    draft.drop_type,
    draft.days_out,
    draft.drop_hour,
    draft.drop_minute,
    (draft.open_days || []).join(","),
    draft.speed_tier,
    draft.prime_speed_tier,
    draft.platform,
  ].join("|");

  useEffect(() => {
    let canceled = false;
    const timer = setTimeout(async () => {
      try {
        const result = await api.windowPreview({
          drop_type: draft.drop_type || null,
          days_out: numberOrNull(draft.days_out),
          drop_hour: numberOrNull(draft.drop_hour),
          drop_minute: numberOrNull(draft.drop_minute) || 0,
          open_days: draft.open_days,
          speed_tier: numberOrNull(draft.speed_tier),
          prime_speed_tier: numberOrNull(draft.prime_speed_tier),
          platform: draft.platform || null,
        });
        if (!canceled) setPreview(result);
      } catch {
        if (!canceled) setPreview(null);
      }
    }, 250);
    return () => {
      canceled = true;
      clearTimeout(timer);
    };
  }, [key]);

  if (!preview) return null;

  return (
    <div className={`dn-preview${preview.ok ? "" : " bad"}`}>
      <p className="head">{preview.message}</p>
      {preview.entries.map((entry) => (
        <p className="row" key={entry.target_date}>
          {/* The verdict already names the drop moment, and says whether it's
              a set-an-alarm one — no need to print the time twice. */}
          <b>{entry.target_label}</b> — {entry.verdict_head}
        </p>
      ))}
    </div>
  );
}

const isResy = (url) => /resy\.com\/cities\//i.test(url || "");

/**
 * Measure: Days out read from the booking page's own calendar instead of an
 * article (Golden Diner's press said 30; Resy's calendar ended 29 days out,
 * 2026-11-03). One press, one read-only check; nothing is saved until Save.
 */
export function MeasureWindow({ draft, onUse }) {
  const [busy, setBusy] = useState(false);
  const [measured, setMeasured] = useState(null);
  const url = draft.booking_url;
  // An answer is about the link it measured; editing the link drops it.
  const found = measured?.url === url ? measured.answer : null;
  if (!isResy(url) || draft.drop_type === "none") return null;
  const setFound = (answer) => setMeasured({ url, answer });

  const measure = async () => {
    setBusy(true);
    try {
      setFound(await api.measureWindow({
        booking_url: url,
        drop_type: draft.drop_type || null,
        drop_hour: numberOrNull(draft.drop_hour),
        drop_minute: numberOrNull(draft.drop_minute) || 0,
      }));
    } catch (error) {
      setFound({ ok: false, message: error.message || String(error) });
    } finally {
      setBusy(false);
    }
  };

  const fits = found?.days_out != null && Number(draft.days_out) !== found.days_out;
  return (
    <div className="dn-field">
      <div className="dn-actions">
        <button type="button" className="btn" onClick={measure} disabled={busy}
          title="Read how far ahead Resy is taking reservations. Read-only; never books.">
          {busy ? "Measuring…" : "Measure on Resy"}
        </button>
        {fits && (
          <button type="button" className="btn btn-primary"
            onClick={() => onUse({ days_out: found.days_out, drop_type: draft.drop_type || "rolling" })}>
            Use {found.days_out} days
          </button>
        )}
      </div>
      {found && (
        <p role="status" className={`dn-preview${found.ok ? "" : " bad"}`}>{found.message}</p>
      )}
    </div>
  );
}

/** When a place releases its tables, for its line in the list; never an hour nobody gave. */
export function releaseWords(row) {
  if (row.drop_type === "none") return "guest list";
  if (!hasReleaseRule(row)) return "release time not known";
  return `${row.drop_type === "rolling" ? `${row.days_out}d` : "monthly"} · ${row.drop_label}`;
}

/**
 * The step before a delete, with what goes and what stays. There is no Undo:
 * the page goes to Notion's trash and the alarms come off one or two calendars.
 */
function DeleteSheet({ row, onClose, onDelete }) {
  const { busy, run, props } = useBusy();
  const keep = useRef(null);
  return (
    <Sheet open={Boolean(row)} onClose={onClose} title={row ? `Delete ${row.name}?` : ""} titleId="dn-delete-title"
      scope="section-dining" closeLabel="Close without deleting" initialFocus={keep}>
      {row && (
        <>
          <p>These go with it:</p>
          <ul>
            <li>its star and votes, and its drop alarms, which come off the calendar</li>
            <li>every check and every drop recorded for it</li>
            <li>its page in Notion, which goes to Notion&apos;s trash</li>
          </ul>
          <p>A night planned there stays planned, by name. There is no Undo here.</p>
          {!row.closed && <p>Closed for good? Tick Closed in the form instead, and its history stays.</p>}
          <div className="dn-actions">
            <button type="button" className="btn" ref={keep} onClick={onClose} disabled={Boolean(busy)}>
              Keep it
            </button>
            <button type="button" className="btn btn-danger" {...props("delete")}
              onClick={() => run("delete", () => onDelete(row))}>
              {busy ? "Deleting…" : `Delete ${row.name}`}
            </button>
          </div>
        </>
      )}
    </Sheet>
  );
}

/** `keep`: what its unsaved typing is kept under (drafts.js), until Save, Cancel or Discard. */
function EditForm({ keep, initial, onSave, onCancel, onDelete, saving }) {
  const [recalled, setRecalled] = useState(() => recallDraft(keep, initial, Object.keys(BLANK)));
  const [opened] = useState(recalled?.draft || initial);
  const [draft, setDraft] = useState(opened);
  const name = useRef(null);
  // As it is typed, not as the form goes. Only opening it again changes nothing.
  useEffect(() => { if (draft !== opened) keepDraft(keep, initial, draft); }, [draft, opened, keep, initial]);

  const discard = () => {
    drafts.delete(keep);
    setRecalled(null);
    setDraft(initial);
    name.current?.focus();
  };

  const set = (field) => (event) => {
    const target = event.target;
    const value = target.type === "checkbox" ? target.checked : target.value;
    setDraft((prev) => ({ ...prev, [field]: value }));
  };

  const toggleDay = (index) => {
    setDraft((prev) => {
      const current = prev.open_days;
      if (current === null || current === undefined) {
        // Was "every day"; turning one off means listing the rest.
        return { ...prev, open_days: [0, 1, 2, 3, 4, 5, 6].filter((d) => d !== index) };
      }
      const next = current.includes(index)
        ? current.filter((d) => d !== index)
        : [...current, index].sort();
      return { ...prev, open_days: next.length === 7 ? null : next };
    });
  };

  // None ticked is "not checked", which the app reads as dinner.
  const toggleMeal = (meal) => {
    setDraft((prev) => {
      const current = prev.meals || [];
      const next = current.includes(meal) ? current.filter((m) => m !== meal) : [...current, meal];
      const ordered = MEALS.map((m) => m.id).filter((m) => next.includes(m));
      return { ...prev, meals: ordered.length ? ordered : null };
    });
  };

  const submit = (event) => {
    event.preventDefault();
    const sent = {
      ...draft,
      days_out: numberOrNull(draft.days_out),
      drop_hour: numberOrNull(draft.drop_hour),
      drop_minute: numberOrNull(draft.drop_minute) || 0,
      speed_tier: numberOrNull(draft.speed_tier),
      prime_speed_tier: numberOrNull(draft.prime_speed_tier),
      neighborhood: draft.neighborhood || null,
      borough: draft.borough || null,
      price_tier: draft.price_tier || null,
      platform: draft.platform || null,
      drop_type: draft.drop_type || null,
      cuisine: draft.cuisine || null,
      michelin: draft.michelin || null,
      difficulty: draft.difficulty || null,
      speed_note: draft.speed_note || null,
      booking_url: draft.booking_url || null,
      tip: draft.tip || null,
      flag_note: draft.flag_note || null,
      open_dates: draft.open_dates || null,
    };
    // An edit sends only what was changed here: the whole row put this form's
    // older copy back over what had changed elsewhere since it opened, and a
    // rolling place with no days out refused every edit for that alone.
    onSave(draft.id ? { id: draft.id, name: draft.name, changes: changedFields(initial, draft, sent) } : sent);
  };

  return (
    <form className="dn-adminform" onSubmit={submit}>
      {recalled && (
        <div className="dn-recalled">
          <p className="dn-tip" role="status">{recalled.words}</p>
          <button type="button" className="btn" onClick={discard} disabled={saving}>Discard it</button>
        </div>
      )}
      <div className="dn-form">
        <Field label="Name">
          <input ref={name} autoComplete="off" className="dn-input" value={draft.name} onChange={set("name")} required />
        </Field>
        <Field label="Neighborhood">
          <input autoComplete="off" className="dn-input" value={draft.neighborhood || ""} onChange={set("neighborhood")} />
        </Field>
        <Field label="Borough">
          <input autoComplete="off" className="dn-input" value={draft.borough || ""} onChange={set("borough")} />
        </Field>
        <Field label="Cuisine">
          <input autoComplete="off" className="dn-input" value={draft.cuisine || ""} onChange={set("cuisine")} />
        </Field>
        <Field label="Price">
          <input autoComplete="off" className="dn-input" style={{ width: 70 }} value={draft.price_tier || ""} onChange={set("price_tier")} />
        </Field>
        <Field label="Michelin">
          <input autoComplete="off" className="dn-input" style={{ width: 70 }} value={draft.michelin || ""} onChange={set("michelin")} placeholder="*" />
        </Field>
        <Field label="Difficulty">
          <select className="dn-select" value={draft.difficulty || ""} onChange={set("difficulty")}>
            {DIFFICULTIES.map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </Field>
        <Field label="Platform">
          <select className="dn-select" value={draft.platform || ""} onChange={set("platform")}>
            {PLATFORMS.map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </Field>
      </div>

      <div className="dn-form">
        <Field label="Drop type">
          <select className="dn-select" value={draft.drop_type || ""} onChange={set("drop_type")}>
            {DROP_TYPES.map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </Field>
        {draft.drop_type === "rolling" && (
          <Field label="Days out">
            <input inputMode="numeric" className="dn-input" style={{ width: 80 }} type="number" min="1" max="365" required={!draft.id}
              value={draft.days_out ?? ""} onChange={set("days_out")} />
          </Field>
        )}
        {draft.drop_type !== "none" && (
          <>
            <Field label="Drop hour">
              <input inputMode="numeric" className="dn-input" style={{ width: 70 }} type="number" min="0" max="23"
                value={draft.drop_hour ?? ""} onChange={set("drop_hour")} />
            </Field>
            <Field label="Minute">
              <input inputMode="numeric" className="dn-input" style={{ width: 70 }} type="number" min="0" max="59"
                value={draft.drop_minute ?? 0} onChange={set("drop_minute")} />
            </Field>
          </>
        )}
      </div>

      <MeasureWindow draft={draft} onUse={(change) => setDraft((prev) => ({ ...prev, ...change }))} />

      <div className="dn-field" style={{ marginTop: 10 }}>
        <span className="dn-label">
          {draft.meals?.length && !draft.meals.includes("dinner") ? "Open days" : "Open for dinner"}
        </span>
        <div className="dn-days">
          {DOW.map((name, index) => {
            const on = draft.open_days === null || draft.open_days === undefined
              ? true
              : draft.open_days.includes(index);
            return (
              <button type="button" key={name} className={`dn-day${on ? " on" : ""}`}
                onClick={() => toggleDay(index)} aria-pressed={on}>
                {name}
              </button>
            );
          })}
          <span className="dn-tip" style={{ margin: 0 }}>
            {draft.open_days === null || draft.open_days === undefined ? "every day" : "selected days only"}
          </span>
        </div>
      </div>

      <div className="dn-field" style={{ marginTop: 10 }}>
        <span className="dn-label">Meals</span>
        <div className="dn-days">
          {MEALS.map((meal) => {
            const on = (draft.meals || []).includes(meal.id);
            return (
              <button type="button" key={meal.id} className={`dn-day${on ? " on" : ""}`}
                onClick={() => toggleMeal(meal.id)} aria-pressed={on}>
                {meal.label}
              </button>
            );
          })}
          <span className="dn-tip" style={{ margin: 0 }}>
            {draft.meals?.length
              ? draft.meals.includes("dinner") ? "as ticked" : "daytime only: no dinner"
              : "not checked, so dinner"}
          </span>
        </div>
      </div>

      <WindowPreview draft={draft} />

      <div className="dn-form">
        <Field label="Speed — whole night">
          <select className="dn-select" value={draft.speed_tier ?? ""} onChange={set("speed_tier")}>
            {SPEEDS.map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </Field>
        <Field label="Speed — 6:00–8:00pm">
          <select className="dn-select" value={draft.prime_speed_tier ?? ""} onChange={set("prime_speed_tier")}>
            {SPEEDS.map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </Field>
      </div>
      <p className="dn-tip">
        Leave the 6:00–8:00pm rating empty unless real scans have established one — blank means
        "no evidence", which is different from "average".
      </p>

      <Field label="Speed note">
        <input autoComplete="off" className="dn-input grow" value={draft.speed_note || ""} onChange={set("speed_note")} />
      </Field>
      <Field label="Booking URL">
        <input autoComplete="off" autoCapitalize="off" autoCorrect="off" spellCheck={false} type="url" inputMode="url" className="dn-input grow" value={draft.booking_url || ""} onChange={set("booking_url")} />
      </Field>

      <div className="dn-form">
        <label className="dn-check-label">
          <input type="checkbox" checked={!!draft.link_verified} onChange={set("link_verified")} />
          Link goes to the venue's own page
        </label>
        <label className="dn-check-label">
          <input type="checkbox" checked={!!draft.starred} onChange={set("starred")} />
          ★ Alarm me when books open
        </label>
        <label className="dn-check-label">
          <input type="checkbox" checked={!!draft.closed} onChange={set("closed")} />
          Closed for good (kept here, left out of nights and alarms)
        </label>
      </div>

      <Field label="Open dates — for places open on set dates (YYYY-MM-DD, comma-separated); a month with any listed uses only those">
        <input autoComplete="off" className="dn-input grow" value={draft.open_dates || ""} onChange={set("open_dates")}
          placeholder="2026-11-04, 2026-11-05" />
      </Field>

      <Field label="Tip">
        <textarea className="dn-textarea" value={draft.tip || ""} onChange={set("tip")} />
      </Field>
      <Field label="Flag — data conflicts, shown as ⚠">
        <textarea className="dn-textarea" value={draft.flag_note || ""} onChange={set("flag_note")} />
      </Field>

      <div className="dn-actions">
        <button type="submit" className="btn" disabled={saving}>
          {saving ? "Saving…" : "Save"}
        </button>
        <button type="button" className="btn" onClick={() => { drafts.delete(keep); onCancel(); }}>Cancel</button>
        {onDelete && (
          <button type="button" className="btn btn-danger" onClick={onDelete}>Delete</button>
        )}
      </div>
    </form>
  );
}

function ImportPanel({ onDone, say }) {
  const [text, setText] = useState("");
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);

  const parse = () => {
    const parsed = JSON.parse(text);
    return Array.isArray(parsed) ? parsed : parsed.restaurants;
  };

  const run = async (dryRun) => {
    setBusy(true);
    try {
      const restaurants = parse();
      const result = await api.importRestaurants({ restaurants, dry_run: dryRun });
      setReport(result);
      if (!dryRun) {
        say(result.message);
        onDone();
      }
    } catch (error) {
      say(error.message || String(error), true);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="dn-adminform">
      <p className="dn-bsub">
        Paste an exported list. Nothing is written until you've seen the preview — matching is
        by name, so re-importing updates rather than duplicates.
      </p>
      <textarea
        className="dn-textarea"
        style={{ minHeight: 120 }}
        placeholder='{"restaurants": [...]}'
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="dn-actions">
        <button type="button" className="btn" onClick={() => run(true)} disabled={busy || !text.trim()}>
          Preview
        </button>
        {report && (report.created > 0 || report.updated > 0) && (
          <button type="button" className="btn btn-primary" onClick={() => run(false)} disabled={busy}>
            Apply {report.created + report.updated} change
            {report.created + report.updated === 1 ? "" : "s"}
          </button>
        )}
      </div>

      {report && (
        <div className="dn-preview">
          <p className="head">{report.message}</p>
          {report.changes
            .filter((change) => change.action !== "unchanged")
            .map((change, index) => (
              <p className="row" key={`${change.name}-${index}`}>
                <b>{change.name}</b> — {change.action}
                {change.fields.length ? `: ${change.fields.join(", ")}` : ""}
                {change.detail ? ` — ${change.detail}` : ""}
              </p>
            ))}
        </div>
      )}
    </div>
  );
}

export default function AdminScreen({ onClose, say, planning, planned, went = 0 }) {
  const [rows, setRows] = useState([]);
  // false, or a draft object to prefill EditForm with — either {...BLANK} from
  // "+ New restaurant", or a discovery's fields from the handoff below.
  const [creating, setCreating] = useState(false);
  const [prefillDiscoveryId, setPrefillDiscoveryId] = useState(null);
  const [importing, setImporting] = useState(false);
  const [saving, setSaving] = useState(false);
  // The place Delete was pressed for, until it is confirmed. The sheet is
  // mounted from the first press on, so it can slide away when closed.
  const [deleting, setDeleting] = useState(null);
  const [deleteUsed, setDeleteUsed] = useState(false);
  // Every filter lives in the address (find.js), so "a casual Thai place open
  // Wednesday" can be bookmarked and survives a refresh.
  const [filters, setFiltersState] = useState(() => readFilters(window.location.hash));
  // The address is written beside the state, not inside its updater (which
  // React may run twice), and keeps React Router's entry state: null wiped its
  // {usr, key, idx}, so the edge swipe back from Restaurants went Home instead
  // of back to the tracker (review, 2026-11-20). City's urlState.js does the same.
  const latest = useRef(filters);
  const setFilters = useCallback((change) => {
    const next = { ...latest.current, ...change };
    latest.current = next;
    window.history.replaceState(window.history.state, "", writeFilters(next, readOpen(window.location.hash)));
    setFiltersState(next);
  }, []);
  // The place open on the list: its card, or its form in the card's place (useOpenPlace.js).
  const place = useOpenPlace(latest, (next) => {
    // The ref follows too, or the next chip merged onto the filters from before the
    // link and put them back (review, 2026-11-20).
    latest.current = next;
    setFiltersState(next);
  });
  const { editing } = place;
  // The Restaurants tab, tapped here: the whole list, as its address says.
  const follow = useEffectEvent(() => place.look());
  useEffect(() => { if (went) follow(); }, [went]);

  const load = useCallback(async () => {
    try {
      const fresh = await api.restaurants();
      setRows(fresh);
      return fresh;
    } catch (error) {
      say(error.message || String(error), true);
      return null;
    }
  }, [say]);

  useEffect(() => {
    load();
  }, [load]);
  useBackOnline(load, [dining.url("/restaurants")]);

  // A discovery's "Approve" button arrives here as "#admin?discovery=42"
  // rather than calling an API directly — the discovery isn't marked approved
  // until the restaurant this prefill becomes is actually saved (see save()
  // below), so canceling this form leaves the discovery untouched in the
  // queue, not stuck in a half-approved state.
  useEffect(() => {
    const match = window.location.hash.match(/[?&]discovery=(\d+)/);
    if (!match) return;
    const discoveryId = Number(match[1]);

    // Strip the param immediately so a refresh (or Cancel navigating away and
    // back) doesn't re-trigger the fetch and re-open the form.
    window.history.replaceState(window.history.state, "", "#admin");

    (async () => {
      try {
        const discovery = await api.discovery(discoveryId);
        setCreating({
          ...BLANK,
          name: discovery.name,
          neighborhood: discovery.neighborhood || "",
          borough: discovery.borough || "",
          cuisine: discovery.cuisine || "",
          tip: discovery.summary || "",
        });
        setPrefillDiscoveryId(discoveryId);
      } catch (error) {
        say(error.message || String(error), true);
      }
    })();
    // Empty deps, deliberately: this only ever runs once, off whatever hash
    // the component mounted with — a hashchange while already on this screen
    // shouldn't re-fire it.
  }, []);

  const newKey = prefillDiscoveryId ? `discovery-${prefillDiscoveryId}` : "new";
  const cancelCreating = () => {
    setCreating(false);
    setPrefillDiscoveryId(null);
  };

  // Opened by its address (a reload, a link): bring its row into view, once. One that is gone closes.
  const arrived = useRef(false);
  const arrive = useEffectEvent(() => {
    if (arrived.current || !rows.length) return;
    arrived.current = true;
    if (place.id == null) return;
    if (rows.some((row) => row.id === place.id)) document.getElementById(rowId(place.id))?.scrollIntoView?.({ block: "center" });
    else place.close();
  });
  useEffect(() => { arrive(); }, [rows]);

  const visible = useMemo(
    () => sortRows(rows.filter((row) => matches(row, filters)), filters.sort),
    [rows, filters]
  );
  const cuisines = useMemo(() => cuisineOptions(rows, filters), [rows, filters]);
  const neighborhoods = useMemo(() => neighborhoodOptions(rows, filters), [rows, filters]);
  const michelin = useMemo(() => michelinOptions(rows, filters), [rows, filters]);
  const booking = useMemo(() => bookingOptions(rows, filters), [rows, filters]);
  const meals = useMemo(() => mealOptions(rows, filters), [rows, filters]);
  const toMeasure = useMemo(() => rows.filter((r) => r.needs_measure).length, [rows]);
  const resy = useMemo(() => rows.filter((r) => r.measurable), [rows]);
  // The day's last release on file among them, when it's an evening one:
  // measured late and after it, no count leans on a release time. Null when
  // the last is earlier in the day, where "late in the evening" says enough.
  const latestRelease = useMemo(() => {
    const last = resy.reduce((best, r) => {
      const at = (r.drop_hour ?? 0) * 60 + (r.drop_minute ?? 0);
      return at > best.at ? { at, label: twelve(r.drop_hour, r.drop_minute ?? 0) } : best;
    }, { at: 0, label: null });
    return last.at >= 18 * 60 ? last.label : null;
  }, [resy]);
  // The search box read as filters ("casual Thai in Greenpoint"), offered, not applied.
  const heard = useMemo(
    () => understand(filters.q, { cuisines, neighborhoods }), [filters.q, cuisines, neighborhoods]
  );
  const closedCount = rows.filter((row) => row.closed).length;
  const bothCount = rows.filter((row) => row.both_want && !row.closed).length;

  // What is open now, for a save that finishes after another form was opened, or the screen was left.
  const now = useRef(null);
  useLayoutEffect(() => {
    now.current = { place, creating: creating && newKey };
    return () => { now.current = null; };
  });

  // Its form, opened for the person: brought into view, with the keyboard on its row.
  const [brought, setBrought] = useState(null);
  useEffect(() => {
    if (brought == null) return;
    const row = document.getElementById(rowId(brought));
    row?.scrollIntoView?.({ block: "start" });
    row?.focus({ preventScroll: true });
  }, [brought]);

  /** The form of a restaurant just added, with what was typed since; not over anything opened meanwhile. */
  const openAdded = (row) => {
    if (!row || !now.current || now.current.creating || now.current.place.id != null) return;
    if (!matches(row, latest.current)) setFilters({ ...EMPTY, sort: latest.current.sort, closed: Boolean(row.closed) });
    now.current.place.edit(row);
    setBrought(row.id);
  };

  const save = async (draft) => {
    // More may be typed before the save is done: then that stays, and so does its form.
    const key = draft.id || newKey;
    const entry = drafts.get(key);
    setSaving(true);
    try {
      let more = null;
      if (draft.id) {
        if (Object.keys(draft.changes).length === 0) {
          say("Nothing was changed.");
          place.doneEditing();
          return;
        }
        await api.updateRestaurant(draft.id, draft.changes);
        const done = savedDraft(key, entry, draft.changes);
        if (done && now.current?.place.editing?.id === draft.id) now.current.place.doneEditing();
        say(`Saved ${draft.name}.`);
      } else {
        let created;
        adding.add(key);
        try {
          created = await api.createRestaurant(draft);
        } finally {
          adding.delete(key);
        }
        if (addedDraft(key, entry, draft, created)) more = created.id;
        if (now.current?.creating === key) cancelCreating();
        say(`Added ${draft.name}.${more ? " What you typed since is in its form, not saved yet." : ""}`);
        // The restaurant now genuinely exists — that success must stand even
        // if the follow-up call below fails, so it gets its own try/catch
        // rather than sharing this one. Worst case on failure: the discovery
        // stays "new" and shows up in the queue again, which just means
        // clicking Approve a second time — not a duplicate restaurant.
        if (prefillDiscoveryId) {
          try {
            await api.approveDiscovery(prefillDiscoveryId, created.id);
          } catch (approveError) {
            say(
              `Added ${draft.name}, but couldn't mark the discovery approved: ${
                approveError.message || approveError
              }`,
              true
            );
          }
        }
      }
      const fresh = await load();
      if (more) openAdded(fresh?.find((row) => row.id === more));
    } catch (error) {
      say(error.message || String(error), true);
    } finally {
      setSaving(false);
    }
  };

  const startNew = () => {
    // Left and come back while one is being added: its form is still kept, and would add it again.
    if (adding.has("new")) {
      say("The last one is still being added. Try again in a moment.", true);
      return;
    }
    setPrefillDiscoveryId(null);
    setCreating({ ...BLANK });
    place.close();
  };

  const star = async (row) => {
    try {
      const saved = await api.updateRestaurant(row.id, { starred: !row.starred });
      setRows((prev) => prev.map((x) => (x.id === saved.id ? saved : x)));
    } catch (error) {
      say(error.message || String(error), true);
    }
  };

  // Measuring is work on the record, so there a tap still opens the form.
  const tap = (row) => {
    if (filters.measure && !isPartner() && place.id !== row.id) place.edit(row);
    else if (editing?.id === row.id) place.doneEditing();
    else place.toggle(row.id);
  };
  const isOpen = (row) => place.id === row.id;

  const remove = async (row) => {
    try {
      await api.deleteRestaurant(row.id);
      drafts.delete(row.id);
      say(`Deleted ${row.name}.`);
      setDeleting(null);
      place.close();
      await load();
    } catch (error) {
      say(error.message || String(error), true);
    }
  };

  const exportJson = async () => {
    try {
      const data = await api.exportRestaurants();
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `restaurants-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (error) {
      say(error.message || String(error), true);
    }
  };

  return (
    <div className="dn-root">
      <p className="dn-eyebrow">Date Night</p>
      <h1 className="dn-title">Restaurants</h1>
      <p className="dn-sub">
        {rows.length} tracked. Tap one to see it and plan a night there.
      </p>

      <div className="dn-actions" style={{ marginBottom: 18 }}>
        <button type="button" className="btn" onClick={onClose}>‹ Back to the tracker</button>
        {/* His partner may star a restaurant and nothing else of it: no new one, no edit, no import
            (the server refuses them too). */}
        {!isPartner() && (
          <button type="button" className="btn" onClick={startNew}>
            + New restaurant
          </button>
        )}
      </div>

      {creating && (
        <EditForm
          key={newKey}
          keep={newKey}
          initial={creating}
          onSave={save}
          onCancel={cancelCreating}
          saving={saving}
        />
      )}

      {/* Measure on Resy is a chore, not a search: its own heading, and the
          search and filters (which don't apply to it) out of the way, so an
          empty filter row can't read as a broken search (2026-11-06). */}
      {filters.measure && (
        <section className="dn-measure-head" aria-labelledby="dn-measure-title">
          <h2 id="dn-measure-title" className="dn-measure-title">Measure on Resy</h2>
          <p className="dn-sub">
            {toMeasure > 0
              ? `${toMeasure} rolling Resy ${toMeasure === 1 ? "place is" : "places are"} still to measure. `
              : `All ${resy.length} rolling Resy places are measured. `}
            Measuring reads each one’s booking calendar to see how far ahead tables open; nothing is saved
            until you choose.
          </p>
          <button type="button" className="btn" onClick={() => setFilters({ measure: false })}>
            ‹ Back to all restaurants
          </button>
        </section>
      )}

      <section className="dn-find" aria-label="Find a restaurant">
        {!filters.measure && (<>
        <input
          type="search"
          enterKeyHint="search"
          autoCorrect="off"
          spellCheck={false}
          autoComplete="off"
          className="dn-input grow"
          aria-label="Search restaurants"
          placeholder="Search, or try “casual Thai in Greenpoint”"
          value={filters.q}
          onChange={(e) => setFilters({ q: e.target.value })}
        />
        <WordsHint heard={heard} onApply={setFilters} />
        <SavedSearches section="dining" value={savable(filters)} canSave={isFiltered(savable(filters)) && !heard}
          suggest={nameFor(filters)}
          onApply={(value) => setFilters({ ...EMPTY, ...value })} />
        <FilterChips label="Occasion" anyLabel="Any" options={OCCASIONS} value={filters.occasion}
          onChange={(occasion) => setFilters({ occasion })} />
        <FilterChips label="Cuisine" anyLabel="Any" options={cuisines} value={filters.cuisine}
          onChange={(cuisine) => setFilters({ cuisine })} />
        <FilterChips label="Neighborhood" anyLabel="Anywhere" options={neighborhoods} value={filters.neighborhood}
          onChange={(neighborhood) => setFilters({ neighborhood })} />
        {/* The three asked most ("casual Italian in Williamsburg") stay out;
            the rest fold, so on a phone the list starts on the first screen.
            Remembered folded or open like every other fold. */}
        <Fold id="dining:more-filters" title="More filters" level={2} defaultOpen={false}
          titleClassName="dn-find-more-title" summary={moreSummary(filters)}>
          <FilterChips label="Price" anyLabel="Any" options={PRICES} value={filters.price} multiple
            onChange={(price) => setFilters({ price })} />
          <FilterChips label="Michelin" anyLabel="Any" options={michelin} value={filters.michelin} multiple
            onChange={(chosen) => setFilters({ michelin: chosen })} />
          <FilterChips label="Booking" anyLabel="Any" options={booking} value={filters.difficulty} multiple
            onChange={(difficulty) => setFilters({ difficulty })} />
          <FilterChips label="Open on" anyLabel="Any day" options={DAYS} value={filters.day}
            onChange={(day) => setFilters({ day })} />
          <FilterChips label="Meal" anyLabel="Any" options={meals} value={filters.meal}
            onChange={(meal) => setFilters({ meal })} />
          <FilterChips label="Sort" options={SORTS} value={filters.sort}
            onChange={(sort) => setFilters({ sort })} />
        </Fold>
        </>)}
        <div className="dn-find-summary">
          <p role="status" className="dn-find-count">
            {filters.measure ? (toMeasure > 0 ? `${visible.length} to measure` : "") : isFiltered(filters)
              ? `${visible.length} of ${rows.length - (filters.closed ? 0 : closedCount)} · ${describe(filters)}`
              : `${visible.length} restaurants`}
          </p>
          {isFiltered(filters) && (
            <button type="button" className="btn" onClick={() => setFilters({ ...EMPTY, sort: filters.sort })}>
              Clear
            </button>
          )}
          {!filters.measure && (resy.length > 0 || toMeasure > 0) && (
            <button type="button" className="btn" aria-pressed={filters.measure}
              title="Rolling Resy places: the ones still to measure, and measuring them all again"
              onClick={() => setFilters({ measure: !filters.measure })}>
              {filters.measure ? "Show all" : toMeasure > 0 ? `To measure (${toMeasure})` : "Measure on Resy"}
            </button>
          )}
          {(bothCount > 0 || filters.both) && (
            <button type="button" className="btn" aria-pressed={filters.both}
              title="The places you both said Want to go"
              onClick={() => setFilters({ both: !filters.both })}>
              {`Both want (${bothCount})`}
            </button>
          )}
          {closedCount > 0 && (
            <button type="button" className="btn" aria-pressed={filters.closed}
              onClick={() => setFilters({ closed: !filters.closed })}>
              {filters.closed ? "Hide closed" : `Show closed (${closedCount})`}
            </button>
          )}
        </div>
        {filters.measure && !isPartner() && (
          <MeasureAll waiting={toMeasure} resy={resy.length} latest={latestRelease} onSaved={load} say={say} />
        )}
      </section>

      {visible.length === 0 && rows.length > 0 && !filters.measure && (
        <div className="dn-find-empty">
          <p>No {describe(filters)} saved yet.</p>
          <a className="btn" href="#discoveries">Look in Discoveries</a>
        </div>
      )}

      {visible.map((row) => (
        <div className="dn-card" key={row.id}>
          {/* The heading holds the button: one inside a button is not listed as a heading. */}
          <h2 className="dn-cheading">
            <button
              type="button"
              className="dn-chead"
              id={rowId(row.id)}
              onClick={() => tap(row)}
              aria-expanded={isOpen(row)}
            >
              <span className="dn-crow">
                <span className="dn-cname">
                  {row.starred && <span className="dn-starred">★ </span>}
                  {row.name}
                  {row.closed && " · closed"}
                  {row.needs_measure && <>{" "}<span className="dn-todo-tag">Measure</span></>}
                </span>{" "}
                <span className="dn-cmeta">
                  {row.platform ? `${row.platform_name} · ` : ""}
                  {releaseWords(row)}
                </span>
              </span>{" "}
              <span className="dn-cwhere">
                {[row.cuisine, row.price_tier, OCCASION_LABEL[row.occasion]].filter(Boolean).join(" · ")}
              </span>{" "}
              <span className="dn-cwhere">
                {row.neighborhood}
                {row.borough ? `, ${row.borough}` : ""}
                {row.daytime_only ? " · daytime only" : ""}
                {row.flag_note ? " · ⚠" : ""}
              </span>
            </button>
          </h2>
          <Votes key={voteKey(row)} restaurant={row} say={say}
            onChange={(saved) => setRows((prev) => prev.map((x) => (x.id === saved.id ? saved : x)))} />
          {isOpen(row) && editing?.id !== row.id && (
            <PlaceCard restaurant={row} planning={planning} planned={planned} onStar={star} onEdit={() => place.edit(row)} />
          )}
          {editing && editing.id === row.id && !isPartner() && (
            <div className="dn-cbody">
              <EditForm
                key={editing.id}
                keep={editing.id}
                initial={editing}
                onSave={save}
                onCancel={place.doneEditing}
                onDelete={() => { setDeleteUsed(true); setDeleting(row); }}
                saving={saving}
              />
            </div>
          )}
        </div>
      ))}

      {/* What you do now and then (which calendars, export, import) comes
          after the list, folded: on a phone it sat above the search and
          filters and pushed them below the first screen (seen in the iOS
          Simulator, 2026-11-01). */}
      {!isPartner() && (
        <Fold id="dining:manage-restaurants" title="Calendars, export and import" level={2} defaultOpen={false}
          titleClassName="dn-find-more-title" summary="Which calendars it reads and writes; the list as JSON">
          <div className="dn-actions">
            <button type="button" className="btn" onClick={exportJson}>Export JSON</button>
            <button type="button" className="btn" onClick={() => setImporting((prev) => !prev)}>
              {importing ? "Close import" : "Import JSON"}
            </button>
          </div>
          {importing && <ImportPanel onDone={load} say={say} />}
          <CalendarSettings say={say} />
        </Fold>
      )}
      {deleteUsed && (
        <Suspense fallback={null}>
          <DeleteSheet row={deleting} onClose={() => setDeleting(null)} onDelete={remove} />
        </Suspense>
      )}
    </div>
  );
}
