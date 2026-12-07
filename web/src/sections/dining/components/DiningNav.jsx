import SectionTabs from "../../../shared/SectionTabs.jsx";
import { tabsOf } from "../../../shared/sections.js";

/**
 * Date Night's four screens as tabs, on every one of them.
 *
 * They were three 9.5px links in the tracker's top corner and a "Back to the
 * tracker" link on the others — Discoveries and the restaurant list are half
 * the section, and they read as fine print. Each tab is a real link (it can
 * be opened in a new tab, and the address names the screen), but a tap goes
 * through `go`, which switches the screen itself rather than waiting on the
 * browser's hashchange event: "Back to the tracker" set the hash and relied
 * on that event alone, and on the phone it sometimes never came.
 */
// The order and names are the section registry's (sections.js), which the
// command palette reads too.
export const TABS = tabsOf("dining").map((t) => ({ hash: t.hash ?? `#${t.id}`, label: t.label }));

/** Which tab a hash belongs to: "#admin?discovery=4" and "#/admin" are Restaurants. */
export function tabOf(route) {
  const plain = String(route || "").replace(/^#\//, "#");
  return TABS.find((t) => t.hash && plain.startsWith(t.hash))?.hash ?? "";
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
