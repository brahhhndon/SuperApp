import { Popover } from '@base-ui/react/popover';
import { useId, useMemo, useRef, useState } from 'react';
import { money } from '../../shared/api.js';
import { useHandBack } from '../../shared/opener.js';
import { grouped } from './categories.js';

/**
 * 1-click inline category picker popover for Activity rows (Wave D1).
 * Lazy-loaded from Activity.jsx so @base-ui/react/popover stays out of the
 * initial Money chunk.
 */
export default function InlineCategory({ tx, categories = [], anchor = null, onClose, onSaved, onApplyRule }) {
  const [query, setQuery] = useState('');
  const [activeIdx, setActiveIdx] = useState(0);
  const [saving, setSaving] = useState('');
  const [error, setError] = useState('');
  const searchRef = useRef(null);
  const handBack = useHandBack(true);
  const listboxId = useId();
  const optionDomId = (id) => `${listboxId}-opt-${id}`;

  const allOptions = useMemo(() => {
    const groups = grouped(categories, { kinds: ['spend', 'bills'], keep: tx?.category });
    const flat = [];
    for (const parent of groups) {
      if (parent.types.length) {
        if (!parent.hidden || parent.id === tx?.category) {
          flat.push({ ...parent, label: `${parent.name} (any)`, group: parent.name });
        }
        for (const child of parent.types) {
          flat.push({ ...child, label: `${parent.name} › ${child.name}`, group: parent.name });
        }
      } else {
        flat.push({ ...parent, label: parent.name, group: '' });
      }
    }
    return flat;
  }, [categories, tx?.category]);

  const options = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return needle ? allOptions.filter((c) => c.label.toLowerCase().includes(needle)) : allOptions;
  }, [allOptions, query]);

  if (!tx) return null;

  const clampedIdx = options.length ? Math.min(activeIdx, options.length - 1) : -1;
  const activeOption = clampedIdx >= 0 ? options[clampedIdx] : null;

  const choose = async (cat) => {
    if (saving || !cat) return;
    setSaving(cat.id);
    setError('');
    try {
      const answer = await money.patch(`/transactions/${encodeURIComponent(tx.id)}`, { category: cat.id });
      const updated = answer?.transaction || {
        ...tx,
        category: cat.id,
        category_name: cat.name || cat.label,
        guess: 0,
        looked_at: tx.looked_at || new Date().toISOString(),
      };
      const undo = answer?.undo != null
        ? () => money.post('/transactions/batch/undo', { undo: answer.undo })
        : null;
      const offerRule = answer?.offer_rule || null;
      const applyRule = onApplyRule
        ? () => onApplyRule({ tx, updated, category: cat, label: cat.label })
        : undefined;
      onSaved?.({ tx, updated, category: cat, label: cat.label, undo, offerRule, applyRule });
      onClose?.();
    } catch (err) {
      setError(err?.message || 'Could not change category.');
      setSaving('');
    }
  };

  const handleSearchKeyDown = (event) => {
    if (event.key === 'ArrowDown') {
      if (!options.length) return;
      event.preventDefault();
      setActiveIdx((i) => (i + 1) % options.length);
    } else if (event.key === 'ArrowUp') {
      if (!options.length) return;
      event.preventDefault();
      setActiveIdx((i) => (i - 1 + options.length) % options.length);
    } else if (event.key === 'Home') {
      if (!options.length) return;
      event.preventDefault();
      setActiveIdx(0);
    } else if (event.key === 'End') {
      if (!options.length) return;
      event.preventDefault();
      setActiveIdx(options.length - 1);
    } else if (event.key === 'Enter') {
      const pick = options.length === 1 ? options[0] : activeOption;
      if (pick) {
        event.preventDefault();
        choose(pick);
      }
    } else if (event.key === 'Escape') {
      event.preventDefault();
      onClose?.();
    }
  };

  return (
    <Popover.Root open onOpenChange={(next) => { if (!next) onClose?.(); }} modal="trap-focus">
      <Popover.Portal>
        <div className="section-money">
          <Popover.Positioner className="money-cat-positioner" anchor={anchor} side="bottom" align="end"
            sideOffset={4} collisionPadding={8}>
            <Popover.Popup className="money-cat-popover" ref={handBack} finalFocus={false}
              initialFocus={(openType) => (openType === 'touch' ? true : searchRef.current)}>
              <div className="money-cat-pop-head">
                <Popover.Title className="money-cat-pop-title">Category</Popover.Title>
                <Popover.Close className="money-cat-pop-close" aria-label="Close category picker">×</Popover.Close>
              </div>
              <label className="money-cat-pop-search-wrap">
                <span className="money-sr">Filter categories</span>
                <input
                  ref={searchRef}
                  type="search"
                  role="combobox"
                  aria-expanded="true"
                  aria-controls={listboxId}
                  aria-autocomplete="list"
                  aria-activedescendant={activeOption ? optionDomId(activeOption.id) : undefined}
                  className="money-cat-pop-search"
                  value={query}
                  placeholder="Filter categories…"
                  autoComplete="off"
                  onKeyDown={handleSearchKeyDown}
                  onChange={(e) => { setQuery(e.target.value); setActiveIdx(0); }}
                />
              </label>
              {error && <p className="money-error" role="alert">{error}</p>}
              {options.length > 0 ? (
                <div id={listboxId} role="listbox" className="money-cat-pop-list" aria-label="Categories">
                  {options.map((cat, idx) => {
                    const current = cat.id === tx.category;
                    const active = idx === clampedIdx;
                    return (
                      <button
                        key={cat.id}
                        id={optionDomId(cat.id)}
                        type="button"
                        role="option"
                        tabIndex={-1}
                        aria-selected={active}
                        className={`money-cat-pop-item${current ? ' is-current' : ''}${active ? ' is-active' : ''}`}
                        disabled={Boolean(saving)}
                        onMouseEnter={() => setActiveIdx(idx)}
                        onClick={() => choose(cat)}
                      >
                        <span>{cat.label}</span>
                        {saving === cat.id ? <span>Saving…</span> : current ? <span><span aria-hidden="true">✓</span><span className="money-sr"> (its category now)</span></span> : null}
                      </button>
                    );
                  })}
                </div>
              ) : (
                <p className="money-cat-pop-empty">No matching categories.</p>
              )}
            </Popover.Popup>
          </Popover.Positioner>
        </div>
      </Popover.Portal>
    </Popover.Root>
  );
}
