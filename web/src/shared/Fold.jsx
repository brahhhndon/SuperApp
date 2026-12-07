import { createElement, useId } from 'react';
import { useFold } from './folds.js';
import './fold.css';

/**
 * A card that folds to its heading, and stays as you left it (folds.js).
 * Shared, so every section's cards fold the same way (2026-10-28).
 *
 * The heading *is* the button, so the title reads the same to a screen reader
 * and the expanded state is announced. `reveal.js` watches `aria-expanded`
 * and brings an opened card into view, as it does everywhere in the app.
 *
 * - `id`: `<section>:<card>`, the key the fold is remembered under.
 * - `eyebrow`: a line above the heading ("Now"), outside it, so the
 *   heading's name stays the card's title.
 * - `summary`: one line shown only while folded, so a folded card still says
 *   what it holds ("Evening · Centro").
 * - `count`: a number beside the title, inside the button, so the chevron
 *   always ends the row.
 * - `aside`: beside the heading, outside the button (a link, a button).
 * - `level`: the heading's level, 2 unless the card sits under an h2.
 * - `className`, `headClassName`, `titleClassName`: the section's own card
 *   look; the fold adds behavior, not a second card style.
 * - `sectionId`, `headingId`: when a card already has anchors or tests that
 *   name them.
 * - anything else (`data-for`) goes on the card's own element.
 * - `region`: make the card a landmark named by its heading (Trip's
 *   panels, which the screen's tests and links treat as regions).
 * - `label`: a region named this rather than by its heading (the Now card
 *   is "Now", not "Noche de Museos").
 */
export default function Fold({
  id, title, count, eyebrow, summary, aside, level = 2, defaultOpen = true,
  className = '', headClassName = '', titleClassName = '', sectionId, headingId, label, region = false, children, ...rest
}) {
  const [open, toggle] = useFold(id, defaultOpen);
  // Per instance, not per key: the same card can be on a page twice (a
  // board's panel and its phone copy, the States page's samples).
  const uid = useId();
  const titleId = headingId || `fold${uid}title`;
  const bodyId = `fold${uid}body`;
  // A card is not a landmark unless it says so: a page of named regions is
  // a page of duplicate landmarks once two cards share a name, and a board
  // already wraps its panels in one (axe, landmark-unique, 2026-10-28).
  const named = label || region;
  return createElement(named ? 'section' : 'div', {
    ...rest,
    id: sectionId,
    'aria-labelledby': named && !label ? titleId : undefined,
    'aria-label': label,
    className: `fold${open ? '' : ' is-folded'}${className ? ` ${className}` : ''}`,
  },
    <>
      {eyebrow && <p className="fold-eyebrow">{eyebrow}</p>}
      <div className={`fold-head${headClassName ? ` ${headClassName}` : ''}`}>
        {createElement(`h${level}`, { id: titleId, className: `fold-title${titleClassName ? ` ${titleClassName}` : ''}` },
          <button type="button" className="fold-toggle" aria-expanded={open} aria-controls={open ? bodyId : undefined} onClick={toggle}>
            <span className="fold-label">{title}</span>
            {/* The space keeps the button's name "Ended or cancelled 2", not
                "cancelled2"; between flex items it takes no room. */}
            {count != null && count !== false && <>{' '}<span className="fold-count">{count}</span></>}
            <span className="fold-mark" aria-hidden="true" />
          </button>)}
        {aside}
      </div>
      {open
        ? <div id={bodyId} className="fold-body">{children}</div>
        : summary ? <p className="fold-summary">{summary}</p> : null}
    </>);
}
