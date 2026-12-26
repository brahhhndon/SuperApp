import { Combobox } from '@base-ui/react/combobox';
import { Dialog } from '@base-ui/react/dialog';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router';
import { searchEverything } from './api.js';
import { findItems, paletteGroups, remember } from './paletteItems.js';
import { useHandBack } from './opener.js';
import { keyLabels } from './shortcuts.js';

/**
 * The command palette (phase 4.2; docs/specs/capture-and-search.md): ⌘K or
 * Ctrl+K from anywhere, the same keys close it. Go to, Find and Do in one
 * list; arrows move, Enter goes, Esc closes and focus returns to where it
 * was. No animation on open or close. Base UI's Dialog and Combobox, the
 * app's one overlay system; loaded the first time it is opened.
 */
const DEBOUNCE_MS = 180;

function Keys({ keys }) {
  if (!keys) return null;
  return (
    <span className="palette-keys" aria-hidden="true">
      {keyLabels(keys).map((step) => <kbd key={step}>{step}</kbd>)}
    </span>
  );
}

export default function Palette({ open, onOpenChange, actions }) {
  const navigate = useNavigate();
  const handBack = useHandBack(open);
  const [query, setQuery] = useState('');
  // With the words they answer: Enter on the last search's top row opened the wrong thing
  // while the new one was still on its way (review, Dec 24 2026).
  const [found, setFound] = useState({ q: '', items: [] });

  useEffect(() => {
    if (!open) return undefined;
    const q = query.trim();
    if (q.length < 2) return undefined;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const items = findItems(await searchEverything(q, { signal: controller.signal }));
        if (!controller.signal.aborted) setFound({ q, items });
      } catch { /* Go to and Do still answer; Find is the extra */ }
    }, DEBOUNCE_MS);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query, open]);

  const change = (next) => {
    if (!next) { setQuery(''); setFound({ q: '', items: [] }); }
    onOpenChange(next);
  };
  const choose = (item) => {
    if (!item) return;
    remember(item.of || item.id);
    change(false);
    if (item.run) item.run();
    else if (item.href) navigate(item.href);
  };
  const groups = paletteGroups({ query, actions, found: found.q === query.trim() ? found.items : [] });

  return (
    <Dialog.Root open={open} onOpenChange={change}>
      <Dialog.Portal>
        <Dialog.Backdrop className="palette-backdrop" />
        <Dialog.Popup className="palette" aria-label="Go to, find or do" ref={handBack} finalFocus={false}>
          <Combobox.Root inline open={open} onOpenChange={change} items={groups} filter={null} autoHighlight
            inputValue={query} onInputValueChange={setQuery} itemToStringLabel={(item) => item?.label || ''}
            onValueChange={choose}>
            <div className="palette-bar">
              <Combobox.Input className="palette-input" placeholder="Go to, find or do…" aria-label="Go to, find or do" />
              {/* A phone has no Esc: a visible way out (Nov 10). */}
              <Dialog.Close className="palette-close" aria-label="Close">×</Dialog.Close>
            </div>
            <Combobox.Empty className="palette-empty">Nothing matches. Search looks further.</Combobox.Empty>
            <Combobox.List className="palette-list">
              {(group) => (
                <Combobox.Group key={group.value} items={group.items}>
                  <Combobox.GroupLabel className="palette-group-label">{group.value}</Combobox.GroupLabel>
                  <Combobox.Collection>
                    {(item) => (
                      <Combobox.Item key={item.id} value={item} className={`palette-item${item.similar ? ' is-similar' : ''}`}>
                        <span className="palette-label">{item.label}</span>
                        {item.hint && <span className="palette-hint">{item.hint}</span>}
                        {item.similar && <span className="palette-hint">AI · similar</span>}
                        <Keys keys={item.keys} />
                      </Combobox.Item>
                    )}
                  </Combobox.Collection>
                </Combobox.Group>
              )}
            </Combobox.List>
          </Combobox.Root>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
