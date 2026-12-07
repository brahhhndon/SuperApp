/**
 * Measure all (2026-11-05): one press reads Resy calendars a few
 * seconds apart, on the server, and saves nothing. Either the places still
 * marked Measure, or every rolling Resy place, measured or not ("what if one
 * is off by a day because of when I measured?").
 *
 * The list comes back with each place's Days out now, what Resy says, and
 * its last measure. Rows with a number are ticked, except where the new read
 * disagrees with the last measure: one of the two was taken between the
 * release time on file and the real one, so that row waits for a decision.
 * Save writes the ticked ones, each marked measured as the single Measure
 * button's would be.
 *
 * The run outlives this screen (core/tasks.py), so a phone that slept comes
 * back to the same list.
 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import api from "../api.js";
import { clockAt } from "../../../shared/time.js";

const POLL_MS = 2000;
const SECONDS_EACH = 3;

// What a finished row offers to save: a number, read fine.
const savable = (item) => item.ok && item.measured != null;
// A new read that disagrees with the place's last measure.
const disagrees = (item) => savable(item) && item.before != null && item.measured !== item.before;

/** "Nov 5, 9:30am": when a place was last measured. */
export function measuredWhen(at) {
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return "";
  return `${d.toLocaleDateString("en-US", { month: "short", day: "numeric" })}, ${clockAt(d)}`;
}

function minutes(count) {
  return Math.max(1, Math.round((count * SECONDS_EACH) / 60));
}

export default function MeasureAll({ waiting, resy, latest, onSaved, say }) {
  const [run, setRun] = useState(null);
  const [ticked, setTicked] = useState({});
  const [saved, setSaved] = useState({});
  const [saving, setSaving] = useState(false);
  const pollRef = useRef(null);

  const stop = useCallback(() => {
    clearInterval(pollRef.current);
    pollRef.current = null;
  }, []);

  // Each row is ticked the first time it arrives, and left alone after that:
  // an untick survives the next poll.
  const take = useCallback((next) => {
    setRun(next);
    setTicked((prev) => {
      const out = { ...prev };
      for (const item of next.results || []) {
        if (!(item.id in out)) out[item.id] = savable(item) && !disagrees(item);
      }
      return out;
    });
    return next;
  }, []);

  const follow = useCallback(() => {
    stop();
    const poll = async () => {
      try {
        const next = take(await api.measureAllProgress());
        if (!next.running) stop();
      } catch {
        // A missed poll isn't worth surfacing: the next one tries again.
      }
    };
    // The interval first, then the first poll (DiscoveriesScreen: the other
    // order leaks an interval when the run has already finished).
    pollRef.current = setInterval(poll, POLL_MS);
    poll();
  }, [stop, take]);

  // A run from earlier (another tab, a phone that slept) is picked up.
  useEffect(() => {
    let live = true;
    api.measureAllProgress().then((found) => {
      if (!live || !found || (!found.running && !(found.results || []).length)) return;
      take(found);
      if (found.running) follow();
    }).catch(() => {});
    return () => {
      live = false;
      stop();
    };
  }, [follow, stop, take]);

  const start = async (scope) => {
    try {
      setTicked({});
      setSaved({});
      // Following only a run still going: a short one can be over by the answer.
      if (take(await api.measureAll(scope)).running) follow();
    } catch (error) {
      say(error.message || String(error), true);
    }
  };

  const results = run?.results || [];
  const chosen = results.filter((item) => ticked[item.id] && savable(item) && !saved[item.id]);

  const saveTicked = async () => {
    setSaving(true);
    let done = 0;
    const failed = [];
    for (const item of chosen) {
      try {
        await api.updateRestaurant(item.id, { days_out: item.measured });
        done += 1;
        setSaved((prev) => ({ ...prev, [item.id]: true }));
      } catch (error) {
        failed.push(`${item.name}: ${error.message || error}`);
      }
    }
    setSaving(false);
    say(failed.length
      ? `Saved ${done}; ${failed.length} didn't save. ${failed.join(" ")}`
      : `Saved ${done} measured Days out.`, failed.length > 0);
    onSaved();
  };

  const buttons = (again) => (
    <>
      {waiting > 0 && (
        <button type="button" className={again ? "btn" : "btn btn-primary"} onClick={() => start("to_measure")}
          disabled={saving}>
          {again ? `Measure the rest (${waiting})` : `Measure all (${waiting})`}
        </button>
      )}
      {resy > 0 && (
        <button type="button" className={!again && !waiting ? "btn btn-primary" : "btn"}
          onClick={() => start("resy")} disabled={saving}>
          Re-measure every Resy place ({resy})
        </button>
      )}
    </>
  );

  // When to run it so no count leans on a release time: late in the evening,
  // after the day's last release on file, nearly every release, on file or
  // real, has happened. A midnight on file that is really 9:00am still reads
  // a day short at 8:00am, so "any time" is never the advice.
  const late = latest ? `late in the evening, after ${latest}` : "late in the evening";
  const when = `Most reliable ${late}: by then the day's releases have happened, so no count depends on a release time being right.`;

  if (!run) {
    return (
      <div className="dn-measure-all">
        <div className="dn-actions">{buttons(false)}</div>
        <p className="dn-muted">
          Reads each place&apos;s Resy calendar in turn, {SECONDS_EACH} seconds apart: about {minutes(waiting || resy)} min
          {waiting > 0 && resy > waiting ? `, or ${minutes(resy)} for every Resy place` : ""}. Re-measuring sets each
          beside its last measure. Nothing is saved until you choose.
        </p>
        <p className="dn-muted">{when}</p>
      </div>
    );
  }

  const changed = results.filter((item) => savable(item) && item.measured !== item.days_out).length;
  const same = results.filter((item) => savable(item) && item.measured === item.days_out).length;
  const unread = results.length - changed - same;
  const split = results.filter(disagrees).length;
  return (
    <div className="dn-measure-all">
      <p role="status" className="dn-measure-all-status">
        {run.running
          ? `Measuring ${run.done} of ${run.total}…`
          : run.error
            ? `Measure all failed: ${run.error}`
            : `Measured ${run.done} of ${run.total}: ${changed} to change, ${same} already right`
              + (split ? `, ${split} disagree with their last measure` : "")
              + (unread ? `, ${unread} couldn't be read.` : ".")}
      </p>
      {run.stopped && <p className="dn-muted">{run.stopped}</p>}
      {results.length > 0 && (
        <ul className="dn-measure-all-list">
          {results.map((item) => (
            <li key={item.id} className={savable(item) ? "" : "is-off"}>
              {savable(item) ? (
                <label className="dn-check-label">
                  <input type="checkbox" checked={Boolean(ticked[item.id])} disabled={saved[item.id] || saving}
                    onChange={(event) => setTicked((prev) => ({ ...prev, [item.id]: event.target.checked }))} />
                  <span className="dn-measure-all-name">{item.name}</span>
                  <span className="dn-measure-all-days">
                    {item.measured === item.days_out
                      ? item.before != null
                        ? `${item.measured} days, as measured ${measuredWhen(item.before_at)}`
                        : `${item.measured} days, as now`
                      : `${item.days_out ?? "—"} → ${item.measured} days`}
                  </span>
                  {saved[item.id] && <span className="dn-measure-all-saved">Saved</span>}
                </label>
              ) : (
                <span className="dn-measure-all-name">{item.name}</span>
              )}
              {disagrees(item) && (
                <p className="dn-measure-all-split">
                  The {measuredWhen(item.before_at)} measure said {item.before}. One of the two was taken between
                  the release time on file and the real one; measure again {late} to settle it, or tick this one to
                  keep today&apos;s.
                </p>
              )}
              <p className="dn-muted">{item.message}</p>
            </li>
          ))}
        </ul>
      )}
      {!run.running && (
        <div className="dn-actions">
          <button type="button" className="btn btn-primary" onClick={saveTicked} disabled={!chosen.length || saving}>
            {saving ? "Saving…" : `Save ${chosen.length} ticked`}
          </button>
          {buttons(true)}
        </div>
      )}
      {!run.running && chosen.length > 0 && (
        <p className="dn-muted">Save today: a measured number is kept for 12 hours, then it&apos;s a typed one.</p>
      )}
      {!run.running && <p className="dn-muted">{when}</p>}
    </div>
  );
}
