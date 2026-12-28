import { tabOf } from "./components/DiningNav.jsx";
import { useAddress } from "./useAddress.js";

/** The night an address opens ("/dining#tracker?night=2026-12-29"), null for none; undefined on another tab. */
export function readNight(hash) {
  if (tabOf(hash) !== "") return undefined;
  return /[?&]night=(\d{4}-\d{2}-\d{2})(&|$)/.exec(String(hash || ""))?.[1] ?? null;
}
const hashOf = (date) => (date ? `#tracker?night=${date}` : "");

/** The keyboard, back on the night's row or its square in the grid: whichever is on screen takes it. */
const giveBack = (date) => {
  for (const day of document.querySelectorAll(`[data-night="${date}"]`)) {
    day.focus({ preventScroll: true });
    if (document.activeElement === day) return;
  }
};

/**
 * The night chosen on the calendar: in the address where it is a sheet over it (below Large), so
 * Back closes it; before, Back left Date Night. Docked beside the calendar there is nothing to
 * close, so a night tapped there adds nothing to the history (useAddress.js).
 */
export function useOpenNight(docked) {
  const { id: picked, show, look } = useAddress({ docked, read: readNight, hashOf, onBack: giveBack });
  const close = () => {
    show(null);
    if (!docked && picked) giveBack(picked);
  };
  return { picked, pick: show, close, readAddress: look };
}
