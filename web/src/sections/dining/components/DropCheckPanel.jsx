import React, { useState } from "react";
import Fold from "../../../shared/Fold.jsx";
import { twelveHour } from "../../../shared/time.js";

/** Whether a verdict has something to say: an offer, a varying drop, or one sighting so far. */
function hasWords(v) {
  if (!v || !v.observations) return false;
  return Boolean(v.proposes_change || v.clears_flag || (!v.settled && v.observed));
}

function VerdictLine({ verdict, onAccept, busy }) {
  return (
    <div className="dn-check-verdict">
        {verdict.proposes_change && (
          <>
            <span>
              {verdict.observations} observations say{" "}
              <strong>{verdict.observed}</strong>, not {verdict.configured}.
            </span>
            <button
              type="button"
              className="btn btn-accent"
              disabled={busy}
              onClick={() => onAccept(verdict.restaurant_id)}
            >
              Use {verdict.observed}
            </button>
          </>
        )}
        {verdict.clears_flag && (
          <>
            <span>
              {verdict.observations} observations agree with {verdict.configured}.
            </span>
            <button
              type="button"
              className="btn btn-accent"
              disabled={busy}
              onClick={() => onAccept(verdict.restaurant_id)}
            >
              Clear the flag
            </button>
          </>
        )}
        {!verdict.settled && verdict.conflicting.length > 0 && (
          <span className="dn-muted">
            Seen at {verdict.observed} and {verdict.conflicting.join(", ")} —
            this one genuinely varies. Keep watching.
          </span>
        )}
        {!verdict.settled && verdict.conflicting.length === 0 && (
          <span className="dn-muted">
            One sighting. One more agreeing and it can be applied.
          </span>
        )}
    </div>
  );
}

/**
 * "Did it drop when we said it would?"
 *
 * The one question the app could never answer for itself. A `flag_note` records
 * that sources disagree — Tock's own FAQ and its own infobox give different
 * release times for the same restaurant — and re-reading those sources is what
 * produced the disagreement, so it cannot resolve it. Watching the inventory
 * appear resolves it, and the person who was watching is you, because the alarm
 * woke you up for exactly that.
 *
 * So this appears only after a drop moment has passed, asks one question, and
 * disappears once answered. It is not a form to go and fill in.
 *
 * Nothing here changes a drop time on its own. Two agreeing observations
 * *propose* a correction and a button applies it, because the drop hour drives
 * calendar alarms and an alarm silently moved by one misremembered morning is
 * worse than a flag left standing.
 */
export default function DropCheckPanel({ pending, verdicts, onRecord, onAccept, busy }) {
  const [drafts, setDrafts] = useState({});

  const asked = pending || [];
  // A verdict whose question is answered: recording takes the question away, and
  // the button it had just offered used to go with it.
  const waiting = new Set(asked.map((row) => row.restaurant_id));
  const settled = Object.values(verdicts || {}).filter((v) => !waiting.has(v.restaurant_id) && hasWords(v));
  if (asked.length === 0 && settled.length === 0) return null;

  const setDraft = (key, patch) =>
    setDrafts((d) => ({ ...d, [key]: { ...(d[key] || {}), ...patch } }));

  return (
    <Fold id="dining:drop-checks" headingId="dropChecksTitle" className="dn-panel" titleClassName="dn-panel-title"
      title="Did it drop?" count={asked.length + settled.length}>
      {settled.map((verdict) => (
        <div className="dn-check" key={`settled:${verdict.restaurant_id}`}>
          <div className="dn-check-head">
            <strong>{verdict.name}</strong>
          </div>
          <VerdictLine verdict={verdict} onAccept={onAccept} busy={busy} />
        </div>
      ))}

      {asked.length > 0 && <p className="dn-panel-note">
        These alarms have already fired. What you saw is the only thing that can
        settle a release time the sources disagree about.
      </p>}

      {asked.map((row) => {
        const key = `${row.restaurant_id}:${row.expected_at}`;
        const draft = drafts[key] || {};
        const verdict = verdicts?.[row.restaurant_id];
        const expected = new Date(row.expected_at);

        return (
          <div className="dn-check" key={key}>
            <div className="dn-check-head">
              <strong>{row.name}</strong>
              <span className="dn-check-when">
                expected {row.expected_time || "—"} ·{" "}
                {expected.toLocaleDateString(undefined, { month: "short", day: "numeric" })}
              </span>
            </div>

            {row.flag_note && <p className="dn-flag">⚠ {twelveHour(row.flag_note)}</p>}

            <div className="dn-check-actions">
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => onRecord({
                  restaurant_id: row.restaurant_id,
                  expected_at: row.expected_at,
                  outcome: "on_time",
                  dropped_at: row.expected_time || null,
                })}
              >
                On time
              </button>

              <label className="dn-check-time">
                or at
                <input
                  type="time"
                  className="dn-input"
                  value={draft.dropped_at || ""}
                  onChange={(e) => setDraft(key, { dropped_at: e.target.value })}
                />
              </label>
              <button
                type="button"
                className="btn"
                disabled={busy || !draft.dropped_at}
                onClick={() => onRecord({
                  restaurant_id: row.restaurant_id,
                  expected_at: row.expected_at,
                  // Which side of the expected time it landed is derivable, and
                  // deriving it here keeps the caller from having to think.
                  outcome: draft.dropped_at < (row.expected_time || "")
                    ? "early" : "late",
                  dropped_at: draft.dropped_at,
                })}
              >
                Record
              </button>

              <button
                type="button"
                className="btn btn-ghost"
                disabled={busy}
                onClick={() => onRecord({
                  restaurant_id: row.restaurant_id,
                  expected_at: row.expected_at,
                  outcome: "no_drop",
                })}
              >
                Nothing dropped
              </button>
            </div>

            {hasWords(verdict) && <VerdictLine verdict={verdict} onAccept={onAccept} busy={busy} />}
          </div>
        );
      })}
    </Fold>
  );
}
