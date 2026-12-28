import React, { useEffect, useId, useRef, useState } from "react";
import api from "../api.js";
import { useBackCloses } from "../../../shared/useBackCloses.js";
import { drafts, keepDraft, tableKey } from "../drafts.js";

/**
 * The places to suggest, each by a name that picks it out alone: two locations of one name say
 * their neighborhoods, so neither is planned for the other.
 */
export function placeNames(restaurants) {
  const open = restaurants.filter((r) => !r.closed);
  const count = new Map();
  for (const r of open) count.set(r.name.toLowerCase(), (count.get(r.name.toLowerCase()) || 0) + 1);
  return open.map((r) => ({
    id: r.id,
    name: r.name,
    label: count.get(r.name.toLowerCase()) > 1 && r.neighborhood ? `${r.name}, ${r.neighborhood}` : r.name,
  }));
}

/** What was typed, as the place it names on the list, or as a place of its own. */
export function placeTyped(text, places) {
  const said = text.trim().replace(/\s+/g, " ");
  const found = places.filter((p) => p.label.toLowerCase() === said.toLowerCase());
  return found.length === 1 ? { id: found[0].id, name: found[0].name } : { name: said };
}

/**
 * "We have a table" (2026-12-28): a booking already made, on Resy or by phone, typed onto the
 * night. A place from the list or any name, and the time. It records; it never books.
 * Back closes the form and leaves the night open. What was typed is kept for its night
 * (drafts.js) until it is saved or canceled: another night tapped used to drop it.
 */
const EMPTY = { name: "", time: "19:00" };

export default function TableForm({ night, onSave }) {
  const [open, setOpen] = useState(false);
  const [places, setPlaces] = useState([]);
  const kept = tableKey(night);
  const [{ name, time }, setTyped] = useState(() => ({ ...EMPTY, ...drafts.get(kept)?.typed }));
  const type = (change) => {
    const next = { name, time, ...change };
    setTyped(next);
    keepDraft(kept, EMPTY, next);
  };
  const [saving, setSaving] = useState(false);
  const listId = useId();
  const opener = useRef(null);
  const close = () => setOpen(false);
  const done = () => {
    drafts.delete(kept);
    setTyped(EMPTY);
    close();
  };
  useBackCloses(open, close);
  // Closed, the keyboard goes back to the button that opened it.
  const wasOpen = useRef(false);
  useEffect(() => {
    if (wasOpen.current && !open) opener.current?.focus({ preventScroll: true });
    wasOpen.current = open;
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    let live = true;
    // Without the list any name can still be typed.
    api.restaurants().then((rows) => { if (live) setPlaces(placeNames(rows)); }).catch(() => {});
    return () => { live = false; };
  }, [open]);

  if (!open) {
    return <button type="button" className="btn" ref={opener} onClick={() => setOpen(true)}>We have a table</button>;
  }

  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    try {
      // Not saved: what was typed stays, to try again.
      if (await onSave(placeTyped(name, places), time)) done();
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="dn-form" onSubmit={submit} aria-label="We have a table">
      <label className="dn-field grow">
        <span className="dn-label">Where</span>
        <input className="dn-input" value={name} onChange={(e) => type({ name: e.target.value })} list={listId}
          autoComplete="off" placeholder="Any place" disabled={saving} required pattern=".*\S.*" />
      </label>
      <datalist id={listId}>
        {places.map((p) => <option key={p.id} value={p.label} />)}
      </datalist>
      <label className="dn-field">
        <span className="dn-label">Time</span>
        <input className="dn-input" type="time" value={time} onChange={(e) => type({ time: e.target.value })} disabled={saving} required />
      </label>
      <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? "Saving…" : "Save"}</button>
      <button type="button" className="btn" onClick={done} disabled={saving}>Cancel</button>
    </form>
  );
}
