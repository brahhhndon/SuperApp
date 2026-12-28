import { useState } from "react";
import { useBackCloses } from "../../shared/useBackCloses.js";
import { onRestaurants, readFilters, readOpen, writeFilters } from "./find.js";
import { useAddress } from "./useAddress.js";

export const rowId = (id) => `dn-place-${id}`;

const read = (hash) => (onRestaurants(hash) ? readOpen(hash) : undefined);
const focusRow = (id) => document.getElementById(rowId(id))?.focus({ preventScroll: true });

/**
 * Which restaurant is open on the list, in the address ("#admin?cuisine=Thai&open=12") with its
 * own history entry (useAddress.js).
 *
 * `editing` is its form, over the card, with an entry of its own as a sheet has: Back from there
 * is back to the card. In To measure a tap opens the form with no card under it (`edit(row)` with
 * nothing open), and Back closes it.
 *
 * `latest` is a ref to the list's filters. They may have changed while the place was open, and
 * the entry under it still has the old ones: closing keeps the new. `onFilters` hears of filters
 * the address brought (a link to another search, Back to an older one).
 */
export function useOpenPlace(latest, onFilters) {
  const [form, setForm] = useState(null);           // { row, alone }
  const { id, show, look } = useAddress({
    read,
    hashOf: (open) => writeFilters(latest.current, open),
    onMoved: (hash) => { setForm(null); onFilters(readFilters(hash)); },
    onBack: (was) => { setForm(null); focusRow(was); },
  });
  const open = (next, editing = null) => {
    setForm(editing);
    show(next);
  };
  const close = () => open(null);
  useBackCloses(Boolean(form && !form.alone), () => { setForm(null); focusRow(id); });

  return {
    id,
    editing: form?.row || null,
    toggle: (next) => (id === next && !form ? close() : open(next)),
    edit: (row) => open(row.id, { row, alone: id !== row.id }),
    /** Cancel or Save: back to the card, or to the list when there was none. */
    doneEditing: () => (form?.alone ? close() : setForm(null)),
    close,
    /** Open what the address says now: a tab tapped moves it with no event. */
    look,
  };
}
