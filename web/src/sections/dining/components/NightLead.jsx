import React, { useState } from "react";
import StatusPill from "../../../shared/StatusPill.jsx";
import { googleDirections, linkProps } from "../../../shared/links.js";
import { twelveHour } from "../../../shared/time.js";
import { isPartner } from "../../../shared/viewer.js";
import { isBooked } from "../planning.jsx";
import { ReserveLink } from "./RestaurantCard.jsx";
import { ConfirmForm } from "./PlannedNights.jsx";

/**
 * What the night is, before anything else on it (2026-12-28): the time, the place and the way
 * there. It was one clause at the end of the calendar's sentence, above lists of other places.
 * One only planned leads too, with where to book it.
 *
 * `restaurant` is the plan's place when the night's lists have it, for its neighborhood and link;
 * a place typed in by name has none.
 */
export default function NightLead({ plan, restaurant, onConfirm, onRemove }) {
  const [timing, setTiming] = useState(false);
  const booked = isBooked(plan);
  const where = restaurant ? [restaurant.neighborhood, restaurant.borough].filter(Boolean).join(", ") : "";
  const maps = googleDirections({ name: plan.display_name, area: restaurant?.neighborhood }, { city: "New York" });
  return (
    <section className={`dn-lead${booked ? " is-booked" : ""}`} aria-label="The plan">
      {plan.reservation_time && <p className="dn-lead-time">{twelveHour(plan.reservation_time)}</p>}
      <h4 className="dn-lead-place">{plan.display_name}</h4>
      {where && <p className="dn-cwhere">{where}</p>}
      <StatusPill tone={booked ? "info" : "neutral"} icon={booked ? "check" : undefined}>
        {booked ? "Booked" : "Not booked yet"}
      </StatusPill>
      {plan.notes && <p className="dn-tip">{plan.notes}</p>}
      <div className="dn-actions">
        {maps && (
          <a className={`btn${booked ? " btn-primary" : ""}`} href={maps} {...linkProps(maps)}
            aria-label={`Directions to ${plan.display_name} in Maps`}>Maps ↗</a>
        )}
        {!booked && restaurant && <ReserveLink restaurant={restaurant} />}
        {onConfirm && !isPartner() && (
          <button type="button" className="btn" aria-expanded={timing} onClick={() => setTiming((on) => !on)}>
            {plan.reservation_time ? "Change time" : booked ? "Add the time" : "Got it?"}
          </button>
        )}
        {onRemove && <button type="button" className="btn" onClick={() => onRemove(plan)}>Remove</button>}
      </div>
      {timing && (
        <ConfirmForm plan={plan} onConfirm={async (target, time) => { await onConfirm(target, time); setTiming(false); }} />
      )}
    </section>
  );
}
