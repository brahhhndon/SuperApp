import { createContext, useContext, useSyncExternalStore } from 'react';

/**
 * Registry for what a screen puts in the frame's Display menu: an Arrange sheet
 * or Board rearrange mode (group "Layout"), and a section's own occasional
 * actions under its name (`group`: Recipe Box's Audit all, Recently deleted and
 * Export, Nov 24, which had a bar fixed over the recipes).
 *
 * Inside <Shell>, screens register their Arrange action here instead of
 * rendering a floating "Arrange" button in the middle of the daily canvas;
 * DisplayMenu reads this store and surfaces the action cleanly in the frame.
 * Outside <Shell> (standalone unit tests), ArrangeButton and Board render
 * their own triggers as before.
 */
export const ShellArrangeContext = createContext(false);

export function useShellArrangeHost() {
  return useContext(ShellArrangeContext);
}

let entries = [];
const listeners = new Set();

function emit() {
  for (const fn of listeners) fn();
}

export function registerArrange(entry) {
  entries = [...entries.filter((e) => e.id !== entry.id), entry];
  emit();
  return () => {
    entries = entries.filter((e) => e.id !== entry.id);
    emit();
  };
}

export function useRegisteredArranges() {
  return useSyncExternalStore(
    (fn) => {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    () => entries,
    () => [],
  );
}

/** The entries as the menu draws them: by `group`, the section's own first and Layout last. */
export function menuGroups(entries) {
  const groups = new Map();
  for (const entry of entries) {
    const name = entry.group || 'Layout';
    groups.set(name, [...(groups.get(name) || []), entry]);
  }
  return [...groups].sort(([a], [b]) => (a === 'Layout') - (b === 'Layout'));
}
