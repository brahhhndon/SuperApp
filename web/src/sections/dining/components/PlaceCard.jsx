import React, { useEffect, useState } from "react";
import api from "../api.js";
import { twelveHour } from "../../../shared/time.js";
import Pending, { usePending } from "../../../shared/Pending.jsx";
import { isPartner } from "../../../shared/viewer.js";
import { hasReleaseRule } from "../board.js";
import { budgetLine, useNightCosts } from "../costs.js";
import { isBooked, todayHere } from "../planning.jsx";
import { mealsLine, ReserveLink, Sources, SpeedMeter } from "./RestaurantCard.jsx";

// Three weeks is far enough to hold the next few weekends.
const LOOK = 21;
const OFFERED = 4;
const WEEKEND = [5, 6, 0];

/** The nights to offer: the next Fridays, Saturdays and Sundays still free, or any if there are none. */
export function toOffer(nights) {
  const free = nights.filter((n) => !n.already_planned);
  const weekend = free.filter((n) => WEEKEND.includes(new Date(`${n.date}T12:00:00`).getDay()));
  return (weekend.length ? weekend : free).slice(0, OFFERED);
}

/**
 * A restaurant, opened from the Restaurants list (2026-12-28): what it is like, Reserve, and
 * the next free evenings to plan it on. A tap opened its edit form until now, so "somewhere
 * Thai" ended in a data form and the place had to be found again inside a night; for the
 * partner a tap opened nothing. The form is behind Edit, the owner's only.
 *
 * `planning` is usePlanning's, and `planned` counts its changes: a new one reads the nights again.
 */
export default function PlaceCard({ restaurant: r, planning, planned, onStar, onEdit }) {
  const [nights, setNights] = useState(null);
  const [here, setHere] = useState([]);
  const [problem, setProblem] = useState("");
  const [other, setOther] = useState("");
  const [busy, setBusy] = useState("");
  const budget = budgetLine(r, useNightCosts());
  const alarmable = hasReleaseRule(r);

  useEffect(() => {
    let live = true;
    Promise.all([api.restaurantNights(r.id, { soonest: true, limit: LOOK }), api.plans()]).then(([answer, plans]) => {
      if (!live) return;
      setNights(answer.nights);
      setHere(plans.filter((p) => p.restaurant_id === r.id));
      setProblem("");
    }).catch((error) => {
      if (!live) return;
      setNights([]);
      setProblem(error.message || String(error));
    });
    return () => { live = false; };
  }, [r.id, planned]);

  const waiting = usePending(!nights);
  const plan = async (date) => {
    setBusy(date);
    try {
      await planning.plan(r, date);
    } finally {
      setBusy("");
    }
  };

  const offered = toOffer(nights || []);
  return (
    <div className="dn-cbody">
      {r.drop_type !== "none" && <SpeedMeter speed={r.speed_tier} />}
      {r.speed_note && <p className="dn-tip">{twelveHour(r.speed_note)}.</p>}
      {mealsLine(r) && <p className="dn-tip">{mealsLine(r)}.</p>}
      {r.tip && <p className="dn-tip">{twelveHour(r.tip)}</p>}
      {r.flag_note && <p className="dn-flag">⚠ {twelveHour(r.flag_note)}</p>}
      {budget && <p className="dn-tip">{budget}</p>}
      <Sources restaurant={r} />

      {here.map((p) => (
        <p className="dn-tip" key={p.id}>
          <b>✓ {isBooked(p) ? "Booked" : "Planned"} for {p.date_label}</b>
          {p.reservation_time ? ` at ${twelveHour(p.reservation_time)}` : ""}
        </p>
      ))}

      {!r.closed && (
        <section className="dn-planfor" aria-label={`Plan ${r.name}`}>
          <h3 className="dn-planfor-title">Plan it for</h3>
          {waiting && <Pending label="Reading the next nights" />}
          {problem && <p className="dn-flag" role="alert">Couldn’t read the next nights: {problem}</p>}
          {offered.map((n) => (
            <button type="button" className="btn dn-planfor-night" key={n.date} disabled={Boolean(busy)}
              aria-busy={busy === n.date || undefined} onClick={() => plan(n.date)}>
              <b>{n.date_label}</b>
              <span>{n.block_type === "maybe" ? `Maybe busy · ${twelveHour(n.verdict_head)}` : twelveHour(n.verdict_head)}</span>
            </button>
          ))}
          <form className="dn-form" onSubmit={(event) => { event.preventDefault(); plan(other); }}>
            <label className="dn-field">
              <span className="dn-label">Another night</span>
              <input className="dn-input" type="date" min={todayHere()} value={other} required
                onChange={(event) => setOther(event.target.value)} />
            </label>
            <button type="submit" className="btn" disabled={!other || Boolean(busy)}>Plan</button>
          </form>
        </section>
      )}

      <div className="dn-actions">
        <ReserveLink restaurant={r} />
        <button type="button" className={`btn${r.starred ? " btn-accent" : ""}`} aria-pressed={Boolean(r.starred)}
          onClick={() => onStar(r)}>
          {alarmable ? (r.starred ? "★ Alarm on" : "☆ Alarm me") : (r.starred ? "★ Starred, no alarm" : "☆ Star")}
        </button>
        {!isPartner() && <button type="button" className="btn" onClick={onEdit}>Edit</button>}
      </div>
    </div>
  );
}
