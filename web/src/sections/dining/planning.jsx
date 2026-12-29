import React, { lazy, Suspense, useLayoutEffect, useRef, useState } from "react";
import api from "./api.js";
import { drafts, tableKey } from "./drafts.js";
import { twelveHour } from "../../shared/time.js";
import { getViewer, isPartner } from "../../shared/viewer.js";

const Sheet = lazy(() => import("../../shared/Sheet.jsx"));

/** Today where the nights are, as a date input wants it: the phone may be in another time zone. */
export const todayHere = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/New_York" });

/** A table, not only an intention: it has a time, or was confirmed without one. */
export function isBooked(plan) {
  return Boolean(plan && !plan.locked && (plan.reservation_time || plan.status === "confirmed"));
}

/** "Don Angie is booked for 7:30pm" */
export function bookedWords(plan) {
  return `${plan.display_name} is booked${plan.reservation_time ? ` for ${twelveHour(plan.reservation_time)}` : ""}`;
}

// `place` is a restaurant on the list, or only a name for one that isn't.
const samePlace = (plan, place) => (place.id != null
  ? plan.restaurant_id === place.id
  : plan.restaurant_id == null && (plan.custom_name || "").toLowerCase() === place.name.toLowerCase());

// What a night was, to put back. Surprise is not in it: planning over one keeps it a
// surprise on the server, and only the owner may say so (removal adds it, below).
const kept = (plan) => ({
  restaurant_id: plan.restaurant_id ?? null,
  custom_name: plan.custom_name ?? null,
  status: plan.status,
  notes: plan.notes ?? null,
  reservation_time: plan.reservation_time ?? null,
});

// The Undo of an action: what the night was, and what that action left, so the server can
// refuse it when someone has changed the night since.
const putBack = (held, left) => api.updatePlan(held.id, { ...kept(held), left_as: { ...kept(held), ...left } });

// How long the section keeps a message with an Undo up (App's `say`).
const UNDO_MS = 8000;

// The night was written and only Google was not: the server's own words for it.
const wasSaved = (error) => /^Saved\b/.test(error?.message || "");

/** Once the history entry a closed sheet left is out, which takes a moment. Never waits long. */
const entryGone = (sheet) => new Promise((resolve) => {
  const until = Date.now() + 1000;
  const look = () => {
    if (!sheet || window.history.state?.sheet !== sheet || Date.now() > until) resolve();
    else setTimeout(look, 10);
  };
  look();
});

const words = (error) => error?.message || String(error);

/**
 * Planning a night and taking one off, the same way from every screen that offers it
 * (2026-12-28). There is one plan per night, so planning a second place replaces the
 * first: a booked one is asked about, and either way Undo brings back the place, the
 * time and the notes. Planning over a booked table used to lose its time without a word.
 *
 * `say(message, isError, action)` is the section's toast; `onChanged` reads the screen again.
 * Draw `ask` once: the question, when there is one.
 */
export function usePlanning({ say, onChanged }) {
  const [asking, setAsking] = useState(null);
  // Mounted from the first question on, so it can slide away when answered.
  const [question, setQuestion] = useState(null);
  const [busy, setBusy] = useState(false);

  // The screen as it is now, not as it was when an Undo was offered.
  const read = useRef(onChanged);
  useLayoutEffect(() => { read.current = onChanged; });

  // From the server, never this device's saved copy, which may predate a booking.
  const planOn = async (date) => {
    let plans;
    try {
      plans = await api.plansNow();
    } catch (error) {
      if (error?.status) throw error;
      throw new Error("The night couldn’t be checked, so nothing was changed. Try again when you’re back online.", { cause: error });
    }
    return plans.find((p) => p.date === date) || null;
  };

  // The last message, so nothing smaller takes an Undo off the screen.
  const last = useRef(null);
  const tell = (message, isError = false, action = null) => {
    last.current = { message, isError, action, at: Date.now() };
    say(message, isError, action);
  };
  const undoIsUp = () => Boolean(last.current?.action) && Date.now() - last.current.at < UNDO_MS;

  // One change at a time: a second tap, before the screen has caught up, is the same tap.
  const running = useRef(null);
  const hold = async (work) => {
    const going = work();
    running.current = going.catch(() => {});
    try {
      return await going;
    } finally {
      running.current = null;
    }
  };

  const refresh = async () => {
    const said = last.current;
    try {
      await read.current();
    } catch {
      // What was saved was saved, and its Undo stays.
      if (said && said === last.current && !said.isError) {
        tell(`${said.message} This screen couldn’t refresh.`, false, said.action);
      }
    }
  };

  /** Do `work` unless a change is already going, then read the screen again. True when it was done, so not while a question waits. */
  const change = async (work) => {
    if (running.current) return false;
    const done = await hold(work);
    if (done !== "asked") await refresh();
    return done === true;
  };

  // An Undo that failed changed nothing, so it is offered again with why.
  const undoing = (work, done) => {
    const action = {
      label: "Undo",
      run: async () => {
        last.current = null;
        while (running.current) await running.current;
        await hold(async () => {
          try {
            tell((await work()) || done);
          } catch (error) {
            if (wasSaved(error)) tell(`${done} ${isPartner() ? "Its calendar event didn’t move." : "Its calendar hold didn’t follow: check it in Google Calendar."}`, true);
            else if (error?.status === 409) tell(words(error), true);
            else tell(`Could not undo that: ${words(error)}`, true, action);
          }
        });
        await refresh();
      },
    };
    return action;
  };

  const put = async (restaurant, date, held, time) => {
    const place = restaurant.id != null ? { restaurant_id: restaurant.id } : { custom_name: restaurant.name };
    const booking = time ? { reservation_time: time, status: "confirmed" } : {};
    const undo = held && undoing(async () => {
      await putBack(held, {
        restaurant_id: null, custom_name: null, status: "planned", notes: null, reservation_time: null, ...place, ...booking,
      });
    }, `${held.display_name} is back.`);
    try {
      const made = await api.plan({ date, ...place, ...booking });
      if (time) drafts.delete(tableKey(date));          // after the question, the form is not asked again
      const when = made?.date_label || held?.date_label;
      tell(
        `${restaurant.name} is ${time ? "booked" : "planned"}${when ? ` for ${when}` : ""}${time ? ` at ${time}` : ""}${held ? `, in place of ${held.display_name}` : ""}.`,
        false,
        undo,
      );
      return true;
    } catch (error) {
      // Saved, with only the calendar behind; or an answer lost on the way back.
      const now = held && !wasSaved(error) ? await planOn(date).catch(() => null) : null;
      const saved = wasSaved(error) || Boolean(now && samePlace(now, restaurant));
      tell(words(error), true, saved ? undo : null);
      return saved;
    }
  };

  // Record `time` on the night as it stands on the server, with the Undo that puts it back.
  const record = async (held, time, said) => {
    const undo = undoing(async () => {
      await putBack(held, { status: "confirmed", reservation_time: time });
    }, "Put back as it was.");
    try {
      await api.confirmPlan(held.id, { reservation_time: time });
      tell(said, false, undo);
      return true;
    } catch (error) {
      tell(words(error), true, wasSaved(error) ? undo : null);
      return wasSaved(error);
    }
  };

  /** Got it? and Change time: the table at `target`, the night on the screen, is at `time`. */
  const confirm = (target, time) => change(async () => {
    let held;
    try {
      held = await planOn(target.date);
    } catch (error) {
      tell(words(error), true);
      return false;
    }
    // The other person may have changed it since; a night not theirs is the server's to refuse.
    const moved = held && !held.locked && ["restaurant_id", "custom_name"].some((key) => (held[key] ?? null) !== (target[key] ?? null));
    if (!held || moved) {
      tell(held ? `That night is ${held.display_name} now, so nothing was changed.`
        : `${target.display_name} isn’t planned any more, so nothing was changed.`, true);
      return false;
    }
    return record(held, time, `Booked ${time}.`);
  });

  /**
   * Plan `restaurant` on `date`. Asks first when another place is booked that night.
   * With a `time`, it is a table already booked, and that is what is recorded.
   */
  const plan = (restaurant, date, time = null) => change(async () => {
    let held;
    try {
      // Read now, not from the screen: the other person may have booked it since.
      held = await planOn(date);
    } catch (error) {
      tell(words(error), true);
      return false;
    }
    if (held && samePlace(held, restaurant) && time) {
      return record(held, time, `${held.display_name} is booked for ${held.date_label} at ${time}.`);
    }
    if (held && samePlace(held, restaurant)) {
      if (!undoIsUp()) tell(`${restaurant.name} is already planned for ${held.date_label}.`);
      return true;
    }
    if (held?.locked) held = null;                 // not theirs to replace: the server says so
    if (isBooked(held)) {
      const next = { restaurant, date, held, time };
      setQuestion(next);
      setAsking(next);
      return "asked";
    }
    return put(restaurant, date, held, time);
  });

  /** Take a night off, with Undo. */
  const takeOff = async (target) => {
    // The server takes the hold off with the night, best effort, whoever removes it.
    const held = Boolean(target.calendar_event_id);
    const undo = undoing(async () => {
      if (await planOn(target.date)) throw new Error("something else is planned that night now.");
      const back = await api.plan({
        date: target.date, ...kept(target), ...(target.surprise ? { surprise: true } : {}),
      });
      if (held && isPartner()) {
        // The hold is on the owner's calendar, and only the owner may put one there.
        return `${target.display_name} is back, but not its calendar hold. ${getViewer().ownerName || "The owner"} can add it again.`;
      }
      if (held) {
        try {
          await api.createHold(back.id);
        } catch {
          return `${target.display_name} is back, but not its calendar hold. Add hold puts it there.`;
        }
      }
      return null;
    }, `${target.display_name} is back.`);
    try {
      await api.deletePlan(target.id);
    } catch (error) {
      // 404: it is off already, from a tap before this one or the other person's.
      if (error?.status !== 404) {
        tell(words(error), true);
        return false;
      }
    }
    tell(`Removed ${target.display_name}.`, false, undo);
    return true;
  };
  const remove = (target) => change(() => takeOff(target));

  /** The card's "✓ Planned": off again, as that night stands on the server. */
  const unplan = (date) => change(async () => {
    let target;
    try {
      target = await planOn(date);
    } catch (error) {
      tell(words(error), true);
      return false;
    }
    return target ? takeOff(target) : true;
  });

  const replace = async () => {
    if (running.current) { setAsking(null); return; }
    const entry = window.history.state?.sheet;
    setBusy(true);
    try {
      await hold(() => put(asking.restaurant, asking.date, asking.held, asking.time));
    } finally {
      setBusy(false);
      setAsking(null);
    }
    // The table form under the question goes when the night is read again, and can take out only
    // the top entry: the question's goes first.
    await entryGone(entry);
    await refresh();
  };

  const ask = question && (
    <Suspense fallback={null}>
      <Sheet open={Boolean(asking)} onClose={() => setAsking(null)} title={bookedWords(question.held)}
        scope="section-dining" closeLabel={`Keep ${question.held.display_name}`}>
        <div className="dn-replace">
          <p>
            {question.held.date_label}. {question.time ? "Recording" : "Planning"} {question.restaurant.name} takes this booking off the app.
            It doesn’t cancel the table: do that with {question.held.display_name}.
          </p>
          <div className="dn-actions">
            <button type="button" className="btn btn-primary" onClick={replace} disabled={busy}>
              {busy ? "Replacing…" : `Replace with ${question.restaurant.name}`}
            </button>
            <button type="button" className="btn" onClick={() => setAsking(null)} disabled={busy}>
              Keep {question.held.display_name}
            </button>
          </div>
        </div>
      </Sheet>
    </Suspense>
  );

  return { plan, confirm, remove, unplan, ask, asking: Boolean(asking) };
}
