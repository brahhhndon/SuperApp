import React, { useState } from "react";
import api from "../api.js";
import { getViewer, isPartner } from "../../../shared/viewer.js";

/**
 * Each person's say on a restaurant (the owner, 2026-11-14: partner voting,
 * "Yes"): Want to go, or Not for me. Yours are the two buttons; theirs is the
 * line beside them, and both saying Want to go reads "You both want to go".
 * Pressing your pressed choice again takes it back. A vote names no night, so
 * there is nothing of a surprise in it.
 *
 * Its state starts from `restaurant`; a caller whose row can change under it
 * keys it on `voteKey(row)` so a new answer from the server starts it again.
 */
export const voteKey = (r) => `${r.id}:${r.vote || ""}:${r.their_vote || ""}`;

export function theirWords(name, vote) {
  if (vote === "yes") return `${name} wants to go`;
  if (vote === "no") return `${name}: not for me`;
  return `${name} hasn’t said`;
}

export default function Votes({ restaurant, onChange, say }) {
  const [mine, setMine] = useState(restaurant.vote || null);
  const [theirs, setTheirs] = useState(restaurant.their_vote || null);
  const [busy, setBusy] = useState(null);

  const who = isPartner() ? getViewer().ownerName : getViewer().partnerName;

  const cast = async (choice) => {
    const next = mine === choice ? null : choice;
    setBusy(choice);
    try {
      const saved = await api.voteRestaurant(restaurant.id, next);
      // What the server said, null included: `??` kept the other person's old vote
      // when the server said they had taken it back (review, 2026-11-15).
      setMine(saved && "vote" in saved ? saved.vote : next);
      setTheirs(saved && "their_vote" in saved ? saved.their_vote : theirs);
      if (onChange && saved) onChange(saved);
    } catch (err) {
      if (say) say(err?.message || "That vote didn’t save. Try again.", true);
    } finally {
      setBusy(null);
    }
  };

  const both = mine === "yes" && theirs === "yes";

  return (
    <div className="dn-votes" role="group" aria-label={`Your vote on ${restaurant.name}`}>
      <button type="button" className="btn" aria-pressed={mine === "yes"} disabled={busy !== null}
        aria-busy={busy === "yes"} onClick={() => cast("yes")}>
        {busy === "yes" ? "Saving…" : "Want to go"}
      </button>
      <button type="button" className="btn" aria-pressed={mine === "no"} disabled={busy !== null}
        aria-busy={busy === "no"} onClick={() => cast("no")}>
        {busy === "no" ? "Saving…" : "Not for me"}
      </button>
      <span className="dn-their-vote">{both ? "You both want to go" : theirWords(who, theirs)}</span>
    </div>
  );
}
