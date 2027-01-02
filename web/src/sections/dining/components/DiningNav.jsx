import FilterChips from "../../../shared/FilterChips.jsx";
import SectionTabs from "../../../shared/SectionTabs.jsx";
import { tabsOf } from "../../../shared/sections.js";

/**
 * Date Night's three tabs, on every one of its screens.
 *
 * Each tab is a real link (it can be opened in a new tab, and the address
 * names the screen), but a tap goes through `go`, which switches the screen
 * itself rather than waiting on the browser's hashchange event: "Back to the
 * tracker" set the hash and relied on that event alone, and on the phone it
 * sometimes never came.
 *
 * Two screens are inside a tab rather than one of their own (2027-01-01):
 * Discoveries in Restaurants, behind the switch below, and Launch in Board,
 * behind LaunchLink. Their addresses are what they were, so old links work.
 */
// The order and names are the section registry's (sections.js), which the
// command palette reads too.
const hashOf = (t) => t.hash ?? `#${t.id}`;
export const TABS = tabsOf("dining").map((t) => ({ hash: hashOf(t), label: t.label, screens: (t.pages || [t]).map(hashOf) }));
const SCREENS = TABS.flatMap((t) => t.screens).filter(Boolean);

/** Which screen a hash opens, "" for the tracker: "#admin?discovery=4" and "#/admin" are "#admin". */
export function screenOf(route) {
  const plain = String(route || "").replace(/^#\//, "#");
  return SCREENS.find((hash) => plain.startsWith(hash)) ?? "";
}

/** Which tab that screen is in: "#discoveries" is in "#admin". */
export function tabOf(route) {
  const screen = screenOf(route);
  return TABS.find((t) => t.screens.includes(screen))?.hash ?? "";
}

/** Restaurants' two lists: the ones you keep, and the new ones the app has found. */
export function PlacesSwitch({ screen, go }) {
  return (
    <div className="dn-places">
      <FilterChips label="Show" value={screen}
        options={[{ id: "#admin", label: "Your list" }, { id: "#discoveries", label: "Discoveries" }]}
        onChange={(id) => { if (id) go(id); }} />
    </div>
  );
}

/** The Launch countdown, beside the release it is for. A link, and a tap goes through `go` as a tab's does. */
export function LaunchLink({ restaurantId, name, go }) {
  const hash = `#launchpad?restaurant=${restaurantId}`;
  return (
    <a className="btn dn-launch" href={`/dining${hash}`} aria-label={`Launch countdown for ${name}`}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button === 1) return;
        event.preventDefault();
        go(hash);
      }}>
      Launch countdown
    </a>
  );
}

export default function DiningNav({ route, go }) {
  const current = tabOf(route);
  // The shared tabs (SectionTabs.jsx) since 2026-11-06: one geometry in every
  // section, and the desktop sidebar's second level. Ids are the hashes, with
  // the tracker's empty one named so it can be chosen.
  return (
    <SectionTabs label="Date Night" className="dn-navbar" current={current || "tracker"}
      onChoose={(id) => go(id === "tracker" ? "" : id)}
      tabs={TABS.map((tab) => ({ id: tab.hash || "tracker", label: tab.label, href: `/dining${tab.hash}` }))} />
  );
}
