import { useId, useLayoutEffect, useRef } from 'react';
import './filters.css';

/**
 * One labeled row of pill toggles: "Occasion: Any · Casual · Date night".
 *
 * Shared because Date Night needed what trip's Explore already drew by hand
 * (CLAUDE.md rule 1). Single choice by default, where a second tap on the
 * chosen pill clears it; `multiple` toggles each pill on its own. With
 * `anyLabel`, a first pill stands for "no filter". Each pill is a button with
 * `aria-pressed`, so the state is never color alone.
 *
 * options: [{ id, label, count? }]
 * value:   the chosen id ('' for none), or an array of ids when `multiple`
 *
 * A pill whose count is 0 isn't shown, unless it's chosen (so it can be
 * cleared), and a row with nothing left to pick and nothing picked isn't
 * drawn at all (2026-11-06: "can we not show anything with a true 0
 * value?"). Pills without a count always show.
 */
export default function FilterChips({ label, options, value, onChange, multiple = false, anyLabel, className = '' }) {
  const id = useId();
  const chosen = multiple ? new Set(value || []) : null;
  const isOn = (option) => (multiple ? chosen.has(option.id) : value === option.id);
  const toggle = (option) => {
    if (multiple) {
      const next = new Set(chosen);
      if (next.has(option.id)) next.delete(option.id); else next.add(option.id);
      onChange(options.map((o) => o.id).filter((o) => next.has(o)));
    } else {
      onChange(value === option.id ? '' : option.id);
    }
  };
  const none = multiple ? chosen.size === 0 : !value;
  const shown = options.filter((o) => o.count !== 0 || isOn(o));
  // On a phone a row is one swipeable line, so a choice arriving from the
  // address ("Thai", far right) could sit off screen, chosen and unseen.
  // Bring the first chosen pill into the row's view: the row's own scroll
  // only, never the page's, and without animation.
  const row = useRef(null);
  // The options too: a row's pills can arrive after the choice does (Date
  // Night's cuisines come with the restaurants), and the chosen one only
  // exists to scroll to once they have.
  const key = `${multiple ? (value || []).join(',') : value}|${shown.map((o) => o.id).join(',')}`;
  useLayoutEffect(() => {
    const el = row.current;
    const on = el?.querySelector('.filter-chip.is-on');
    if (!el || !on || el.scrollWidth <= el.clientWidth) return;
    const left = on.offsetLeft - el.offsetLeft;
    if (left < el.scrollLeft || left + on.offsetWidth > el.scrollLeft + el.clientWidth) {
      el.scrollLeft = Math.max(0, left - el.clientWidth / 2 + on.offsetWidth / 2);
    }
  }, [key]);
  if (shown.length === 0 && none) return null;
  return (
    <div className={className ? `filter-set ${className}` : 'filter-set'}>
      <p className="filter-label" id={id}>{label}</p>
      <div className="filter-row" data-scroll-hint role="group" aria-labelledby={id} ref={row}>
        {anyLabel && (
          <button type="button" className={`filter-chip${none ? ' is-on' : ''}`} aria-pressed={none}
            onClick={() => onChange(multiple ? [] : '')}>
            {anyLabel}
          </button>
        )}
        {shown.map((option) => (
          <button key={option.id} type="button" className={`filter-chip${isOn(option) ? ' is-on' : ''}`}
            aria-pressed={isOn(option)} onClick={() => toggle(option)}>
            {option.label}
            {option.count !== undefined && <>{' '}<span className="filter-count">{option.count}</span></>}
          </button>
        ))}
      </div>
    </div>
  );
}
