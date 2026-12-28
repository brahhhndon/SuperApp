import React, { useEffect, useState } from "react";
import NightLead from "./NightLead.jsx";
import TableForm from "./TableForm.jsx";
import { useBusy } from "../../../shared/useBusy.js";
import RestaurantCard from "./RestaurantCard.jsx";
import { isBooked } from "../planning.jsx";
import { isPartner } from "../../../shared/viewer.js";

function Bucket({ label, color, items, sub, isOpen, onToggle, warn, children }) {
  if (!items.length) return null;
  return (
    <div className="dn-bucket">
      <button type="button" className="dn-bhead" onClick={onToggle} aria-expanded={isOpen}>
        <span className={`dn-chev${isOpen ? " open" : ""}`}>›</span>
        <span style={color ? { color } : undefined}>{label}</span>
        <span className="ct">{items.length}</span>
        {warn > 0 && <span className="warn">⚠ {warn}</span>}
        <span className="rule" />
      </button>
      {isOpen && (
        <div className="dn-bbody">
          {sub && <p className="dn-bsub">{sub}</p>}
          {children}
        </div>
      )}
    </div>
  );
}

/** Not gone, by a live check or by the estimate. A place that sells out in minutes is "a slim
    chance" on the day it opens, which is not "probably". */
function probablyThere({ verdict: v }) {
  return v?.cls !== "cold" && (v?.live || v?.speed_used !== 1);
}

const FIRST_SHOWN = 8;

/** The best few of a long list, and the rest a tap away: a hundred open places is not an answer. */
function BestFew({ rows, render }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, FIRST_SHOWN);
  return (
    <>
      {render(shown)}
      {rows.length > shown.length && (
        <button type="button" className="btn dn-more" onClick={() => setAll(true)}>
          Show all {rows.length}
        </button>
      )}
    </>
  );
}

const BLOCK_TYPES = [
  ["", "Free — nothing on the calendar"],
  ["maybe", "Maybe — might not work"],
  ["busy", "Busy — evening is gone"],
  ["booked", "Booked — already have plans"],
];

/**
 * Editing a night's calendar block by hand. This is what carries the app
 * through Phase 1, and it stays useful afterwards: the Google sync owns only
 * rows it created, so anything you set here survives every future sync.
 */
function BlockEditor({ block, date, onSave, onDelete }) {
  const [open, setOpen] = useState(false);
  const [blockType, setBlockType] = useState(block ? block.block_type : "");
  const [label, setLabel] = useState(block ? block.label || "" : "");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setBlockType(block ? block.block_type : "");
    setLabel(block ? block.label || "" : "");
    setOpen(false);
  }, [date, block]);

  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    try {
      if (!blockType) {
        if (block) await onDelete(block);
      } else {
        await onSave({ date, block_type: blockType, label: label.trim() || null });
      }
      setOpen(false);
    } finally {
      setSaving(false);
    }
  };

  if (!open) {
    return (
      <button type="button" className="btn" onClick={() => setOpen(true)}>
        {block ? "Edit this night's calendar block" : "+ Mark this night busy or maybe"}
      </button>
    );
  }

  return (
    <form className="dn-form" onSubmit={submit} style={{ marginBottom: 18 }}>
      <div className="dn-field">
        <label className="dn-label" htmlFor="block-type">
          This evening is
        </label>
        <select
          id="block-type"
          className="dn-select"
          value={blockType}
          onChange={(e) => setBlockType(e.target.value)}
        >
          {BLOCK_TYPES.map(([value, text]) => (
            <option key={value} value={value}>
              {text}
            </option>
          ))}
        </select>
      </div>
      {blockType && (
        <input
          autoComplete="off"
          className="dn-input grow"
          placeholder="Label, e.g. Family visiting"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
        />
      )}
      <button type="submit" className="btn" disabled={saving}>
        {saving ? "Saving…" : "Save"}
      </button>
      <button type="button" className="btn" onClick={() => setOpen(false)}>
        Cancel
      </button>
      {block && block.source === "google_sync" && (
        <p className="dn-tip" style={{ flexBasis: "100%" }}>
          This block came from Google Calendar. Editing it makes it yours, and future syncs
          will leave it alone.
        </p>
      )}
    </form>
  );
}

/**
 * Whether this night is planned at this restaurant. By id, not by name: two places
 * with one name (two locations) showed both as planned, and Plan on the second
 * un-planned the first (review, 2026-11-15).
 */
export function plannedHere(night, restaurant) {
  const planned = night?.plan?.restaurant_id;
  return planned != null && planned === restaurant?.id;
}

function daysOutWords(days) {
  if (days === 0) return "Tonight";
  return `${days} day${days === 1 ? "" : "s"} out`;
}

/** A night that could not be read: why, and Try again, as a sheet or a panel like the night itself. */
function NightProblem({ problem, onRetry, onClose }) {
  const { busy, run, props } = useBusy();
  const label = new Date(`${problem.date}T12:00:00`)
    .toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
  return (
    <div className="dn-detail is-open">
      <div className="dn-dhead">
        <h3 className="dn-dtitle">{label}</h3>
        {onClose && (
          <button type="button" className="dn-dclose" onClick={onClose}>
            <span aria-hidden="true">✕</span>
            <span className="visually-hidden">Close {label}</span>
          </button>
        )}
      </div>
      <p className="dn-flag" role="alert">⚠ {problem.message}</p>
      <button type="button" className="btn" {...props("again")} onClick={() => run("again", onRetry)}>
        {busy ? "Trying…" : "Try again"}
      </button>
    </div>
  );
}

export default function NightDetail({
  night,
  problem = null,
  onRetry,
  openBuckets,
  toggleBucket,
  openCards,
  toggleCard,
  onPlan,
  onConfirm,
  onRemove,
  onTable,
  onLogScan,
  onLiveCheck,
  onToggleStar,
  onSaveBlock,
  onDeleteBlock,
  onClose,
  docked = false,
  covered = false,
}) {
  // Escape closes the sheet.
  //
  // Below Large (1200px) this is a sheet over the calendar and leaving it any other way
  // means finding a small ✕ — which is exactly the trap the recipe sheet already
  // had a paragraph about. On a wide screen the night is a docked panel with
  // nothing to close: Escape there emptied it, and the night the app had chosen
  // itself did not come back.
  //
  // Nor does it while a question is open over the night (`covered`): that Escape
  // answers the question.
  //
  // The hook sits above the early return because hooks must not be conditional;
  // `onClose` being absent is what makes it a no-op, not the lack of a night.
  useEffect(() => {
    if (!onClose || docked || covered) return undefined;
    const onKey = (event) => { if (event.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose, docked, covered]);

  if (problem) return <NightProblem key={problem.date} problem={problem} onRetry={onRetry} onClose={onClose} />;

  if (!night) {
    // Not `is-open`, so it stays an inline hint under the calendar rather than
    // becoming the docked panel. There is nothing to dock.
    return (
      <div className="dn-detail">
        <div className="dn-empty">
          Pick any night. Restaurants group into three categories — tap a
          category to open it, tap any restaurant to see the full detail.
        </div>
      </div>
    );
  }

  // A surprise of his, to his partner: the date is taken and that is all (the server sends no
  // restaurant, notes or time, and refuses planning over it). Nothing to open, plan or edit.
  if (night.plan?.locked) {
    return (
      <div className="dn-detail is-open">
        <div className="dn-dhead">
          <h3 className="dn-dtitle">{night.date_label}</h3>
          {onClose && (
            <button type="button" className="dn-dclose" onClick={onClose}>
              <span aria-hidden="true">✕</span>
              <span className="visually-hidden">Close {night.date_label}</span>
            </button>
          )}
        </div>
        <p className="dn-dnote">That evening is already taken.</p>
      </div>
    );
  }

  const alarm = night.alarm || [];
  // The server sorts these by odds (booking_window.by_odds).
  const openNow = night.open_now || [];
  const likely = openNow.filter(probablyThere);
  const gone = openNow.filter((row) => !probablyThere(row));
  // No release rule on file: neither closed nor something to set an alarm for.
  const unknown = (night.out || []).filter((row) => row.window?.state === "unknown");
  const out = (night.out || []).filter((row) => row.window?.state !== "unknown");
  const clashes = night.clashes || [];
  const place = [...alarm, ...openNow, ...(night.out || [])].find((row) => plannedHere(night, row.restaurant));
  // Unfolded as the night opens, unless there is a table already: then the question is answered.
  const likelyOpen = openBuckets.likely ?? !isBooked(night.plan);
  const renderList = (rows) =>
    rows.map((row) => (
      <RestaurantCard
        key={row.restaurant.id}
        row={row}
        daysOut={night.days_out}
        isOpen={!!openCards[row.restaurant.id]}
        onToggle={() => toggleCard(row.restaurant.id)}
        isPlanned={plannedHere(night, row.restaurant)}
        onPlan={() => onPlan(row.restaurant)}
        onLogScan={(payload) => onLogScan({ ...payload, date: night.date })}
        onLiveCheck={onLiveCheck ? () => onLiveCheck({ restaurant_id: row.restaurant.id, date: night.date }) : undefined}
        onToggleStar={onToggleStar}
        scansForNight={night.scans}
        nightDate={night.date}
      />
    ));

  return (
    <div className="dn-detail is-open">
      <div className="dn-dhead">
        <h3 className="dn-dtitle">{night.date_label}</h3>
        <span className="dn-cmeta">{daysOutWords(night.days_out)}</span>
        {/* The close is only reachable below Large (1200px), where this is a sheet over
            the calendar. On a wide screen it is a docked column that nothing
            covers, so dismissing it would just leave a hole — picking another
            night replaces it in place, which is the whole point of docking. */}
        {onClose && (
          <button type="button" className="dn-dclose" onClick={onClose}>
            <span aria-hidden="true">✕</span>
            <span className="visually-hidden">Close {night.date_label}</span>
          </button>
        )}
      </div>
      {night.plan && night.plan.status !== "cancelled" && (
        <NightLead key={night.plan.id} plan={night.plan} restaurant={place?.restaurant} onConfirm={onConfirm} onRemove={onRemove} />
      )}
      <p className="dn-dnote">
        {night.block
          ? `Calendar says: ${night.block.label || night.block.block_type}${
              night.block.origins && night.block.origins.length > 1
                ? ` (${night.block.origins.join(" and ")})`
                : ""
            }.`
          : "Nothing on the calendar this evening."}
      </p>

      {/* Recording a booking is the owner's, as Got it? is. */}
      {onTable && !isPartner() && !isBooked(night.plan) && (
        <div className="dn-table"><TableForm key={night.date} night={night.date} onSave={(where, time) => onTable(where, night.date, time)} /></div>
      )}

      {/* His partner marks an evening too (2026-11-13), but not a day from his Google Calendar. */}
      {(!isPartner() || night.block?.source !== "google_sync") && (
        <BlockEditor
          block={night.block}
          date={night.date}
          onSave={onSaveBlock}
          onDelete={onDeleteBlock}
        />
      )}

      <div style={{ height: 18 }} />

      <Bucket
        label="You can probably get"
        color="var(--sage)"
        items={likely}
        sub="Best chance first. These are estimates from how fast each place usually fills, unless a card says Live."
        isOpen={likelyOpen}
        onToggle={() => toggleBucket("likely", !likelyOpen)}
      >
        <BestFew key={night.date} rows={likely} render={renderList} />
      </Bucket>

      <Bucket
        label="Set an alarm"
        color="var(--brass)"
        items={alarm}
        sub="Bookings haven't opened for this night yet. Everyone starts even."
        isOpen={!!openBuckets.alarm}
        onToggle={() => toggleBucket("alarm")}
        warn={clashes.length}
      >
        {clashes.map((clash, index) => (
          <div className="dn-clash" key={index}>
            <h4 className="dn-clash-title">Pick one</h4>
            <p>{clash.note}</p>
          </div>
        ))}
        {renderList(alarm)}
      </Bucket>

      <Bucket
        label="Mostly gone"
        color="var(--bone-dim)"
        items={gone}
        sub="Their books opened a while ago. Each card says what's left to try: a cancellation alert, or walking in."
        isOpen={!!openBuckets.gone}
        onToggle={() => toggleBucket("gone")}
      >
        {renderList(gone)}
      </Bucket>

      <Bucket
        label="Release time not known"
        color="var(--bone-dim)"
        items={unknown}
        sub="Nothing saved says when these release their tables, so no alarm can be set. Fill in the drop on the Restaurants screen."
        isOpen={!!openBuckets.unknown}
        onToggle={() => toggleBucket("unknown")}
      >
        {renderList(unknown)}
      </Bucket>

      <Bucket
        label="Not this night"
        color="var(--bone-dim)"
        items={out}
        isOpen={!!openBuckets.out}
        onToggle={() => toggleBucket("out")}
      >
        {renderList(out)}
      </Bucket>
    </div>
  );
}
