import React, { useState } from "react";
import { url } from "../api.js";
import { twelveHour } from "../../../shared/time.js";
import SwipeRow from "../../../shared/SwipeRow.jsx";
import Fold from "../../../shared/Fold.jsx";
import StatusPill from "../../../shared/StatusPill.jsx";
import { isPartner } from "../../../shared/viewer.js";

/** Recording the time you actually got, so the hold stops saying 7:00pm. */
export function ConfirmForm({ plan, onConfirm }) {
  const [time, setTime] = useState(plan.reservation_time || "19:00");
  const [saving, setSaving] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    try {
      await onConfirm(plan, time);
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="dn-form" onSubmit={submit} style={{ marginBottom: 8 }}>
      <label className="dn-field">
        <span className="dn-label">Booked for</span>
        <input
          className="dn-input"
          style={{ width: 110 }}
          type="time"
          value={time}
          onChange={(e) => setTime(e.target.value)}
          required
        />
      </label>
      <button type="submit" className="btn" disabled={saving}>
        {saving ? "Saving…" : "Confirm time"}
      </button>
    </form>
  );
}

/**
 * The nights you've decided on, and the two ways to get them into a calendar:
 * download an .ics, or — once Google is authorized — write a real hold.
 *
 * Creating a hold is always this button. Nothing writes to your calendar on a
 * schedule.
 */
export default function PlannedNights({
  plans,
  googleReady,
  onJump,
  onRemove,
  onHold,
  onRemoveHold,
  onConfirm,
  onSurprise,
  busyId,
}) {
  const [confirming, setConfirming] = useState(null);
  // His partner may plan a night and remove one, but not hold, confirm or make a surprise
  // (the calendar is his), and a surprise of his reads to her as taken: a date and "Busy",
  // with nothing to open, change or remove (the server refuses all of it).
  const partner = isPartner();

  if (!plans.length) return null;

  return (
    <Fold id="dining:planned" className="dn-planned dn-fold" titleClassName="dn-btitle"
      title="Your planned nights" count={plans.length}>

      {plans.map((plan) => (plan.locked ? (
        <div className="dn-prow dn-prow-busy" key={plan.id}>
          <span className="dn-pjump">
            <span className="dn-pdate">{plan.date_label}</span>
            <span className="dn-pname">Busy</span>
          </span>
        </div>
      ) : (
        <React.Fragment key={plan.id}>
        {/* Swipe left for Booked and Remove; the same buttons are in the row. */}
        <SwipeRow
          alsoInRow
          label={plan.display_name}
          actions={[
            ...(partner ? [] : [{ label: plan.reservation_time ? "Change time" : "Booked", onAct: () => setConfirming(plan.id) }]),
            ...(onSurprise && !partner ? [{ label: plan.surprise ? "Not a surprise" : "Surprise", onAct: () => onSurprise(plan, !plan.surprise) }] : []),
            { label: "Remove", tone: "critical", onAct: () => onRemove(plan) },
          ]}
        >
        <div className="dn-prow">
          <button type="button" className="dn-pjump" onClick={() => onJump(plan.date)}>
            <span className="dn-pdate">{plan.date_label}</span>
            <span className="dn-pname">{plan.display_name}</span>
            {/* Booked or not, in words: the time alone in a green outline
                said "booked" only to someone who knew the code. */}
            {plan.reservation_time ? (
              <StatusPill tone="info" icon="check">Booked · {twelveHour(plan.reservation_time)}</StatusPill>
            ) : (
              <StatusPill>Not booked yet</StatusPill>
            )}
            {plan.calendar_event_id && <span className="dn-phold">On calendar</span>}
          </button>

          {/* A surprise: the calendar hold says only "Busy", and Money keeps
              the charge private when it lands (server/nights.py). */}
          {onSurprise && !partner && (
            <button
              type="button"
              className="btn"
              aria-pressed={Boolean(plan.surprise)}
              onClick={() => onSurprise(plan, !plan.surprise)}
              disabled={busyId === plan.id}
              title={plan.surprise
                ? "The calendar says only Busy, and Money keeps the charge private"
                : "Hide where you're going: the calendar will say only Busy"}
            >
              {plan.surprise ? "Surprise ✓" : "Surprise"}
            </button>
          )}

          {!partner && (
            <>
              <button
                type="button"
                className="btn"
                onClick={() => setConfirming(confirming === plan.id ? null : plan.id)}
                title="Record the time you actually booked"
              >
                {plan.reservation_time ? "Change time" : "Got it?"}
              </button>

              {plan.calendar_event_id ? (
                <button
                  type="button"
                  className="btn"
                  onClick={() => onRemoveHold(plan)}
                  disabled={busyId === plan.id}
                >
                  Remove hold
                </button>
              ) : (
                <button
                  type="button"
                  className="btn"
                  onClick={() => onHold(plan)}
                  disabled={!googleReady || busyId === plan.id}
                  title={
                    googleReady
                      ? "Create a 7:00–9:00pm hold on your Google Calendar"
                      : "Authorize Google Calendar first"
                  }
                >
                  {busyId === plan.id ? "Working…" : "Add hold"}
                </button>
              )}
            </>
          )}
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            onClick={() => onRemove(plan)}
            aria-label={`Remove the plan for ${plan.date}`}
          >
            ✕
          </button>
        </div>
        </SwipeRow>
        {confirming === plan.id && (
          <ConfirmForm
            plan={plan}
            onConfirm={async (target, time) => {
              await onConfirm(target, time);
              setConfirming(null);
            }}
          />
        )}
        </React.Fragment>
      )))}

      {/* The .ics holds his nights, surprises among them: not his partner's to download. */}
      {!partner && (
        <>
          <a className="btn" href={url("/api/planned-nights/export.ics")}>
            Download .ics — {plans.length} night{plans.length === 1 ? "" : "s"}
          </a>
          <p className="dn-icsnote">
            Opens straight into Google Calendar or Apple Calendar's import screen. Each hold is a
            placeholder 7:00–9:00pm block — swap in the real time once you've got the reservation.
          </p>
        </>
      )}
    </Fold>
  );
}
