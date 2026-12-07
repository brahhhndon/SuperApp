import { Children, useId } from 'react';
import './inset-list.css';

/**
 * An inset grouped list, as iOS Settings draws one (2026-11-08, Money's
 * purchase sheet: "a bit complicated with all of the buttons and values …
 * Let's make this very intuitive"). Short groups of one-line rows, each a
 * label on the left and its value on the right, muted. Nothing looks
 * editable until it is tapped.
 *
 *   - `InsetGroup`: a titled group. Rows that render nothing are dropped, and
 *     a group left with none draws nothing.
 *   - `InsetRow`: one row. With `onToggle` it opens in place (the heading is
 *     the button, `aria-expanded`, a chevron that turns down) and shows its
 *     `children` under it; the caller keeps one open at a time. With
 *     `onClick` it is an action or a way elsewhere (a chevron pointing on).
 *     With neither it only says its value; `wrap` lets a long one (the
 *     bank's text) run onto more lines. `error` shows under the row it
 *     belongs to, open or not.
 *   - `InsetSwitch`: a row that is a switch (`role="switch"`), its label on
 *     the left.
 *   - `InsetChoice`: two or three choices side by side, one pressed (a
 *     segmented control, `aria-pressed`).
 *
 * `unsaved`: a change typed or chosen in the open row and not saved yet,
 * said in words on the row ("Unsaved"), so leaving it is never a surprise.
 *
 * The button's name is "Label, value" ("Category, Groceries"), so a screen
 * reader hears the pair the eye reads, and it holds the row's visible words
 * (WCAG 2.5.3); `name` overrides it.
 */

export function InsetGroup({ title, children, className = '' }) {
  const id = useId();
  const rows = Children.toArray(children).filter(Boolean);
  if (!rows.length) return null;
  return (
    <section className={`inset-group ${className}`.trim()} aria-labelledby={title ? id : undefined}>
      {title && <h3 className="inset-title" id={id}>{title}</h3>}
      <ul className="inset-rows">{rows}</ul>
    </section>
  );
}

export function InsetRow({
  label, value, tag, unsaved = false, name, open = false, onToggle, onClick, error, wrap = false, children, className = '',
}) {
  const id = useId();
  const said = name || [label, typeof value === 'string' || typeof value === 'number' ? value : '', tag || '',
    unsaved ? 'Unsaved' : ''].filter((w) => w !== '' && w != null).join(', ');
  const inner = (
    <>
      <span className="inset-label">{label}</span>
      {/* Spaces between the words, which a flex row never draws: without
          them the row's text reads "NameBlue Bottle", and the name no
          longer holds its visible words (WCAG 2.5.3, axe's
          label-content-name-mismatch). */}
      {' '}
      {(value != null && value !== '') || tag || unsaved ? (
        <span className="inset-value">
          {value != null && value !== '' && <span className="inset-value-text">{value}</span>}
          {tag && <>{' '}<span className="inset-tag">{tag}</span></>}
          {unsaved && <>{' '}<span className="inset-tag is-unsaved">Unsaved</span></>}
        </span>
      ) : null}
      {(onToggle || onClick) && <span className={`inset-mark${onToggle ? ' is-fold' : ''}`} aria-hidden="true" />}
    </>
  );
  const head = onToggle ? (
    <button type="button" className="inset-head" aria-label={said} aria-expanded={open}
      aria-controls={open ? `${id}body` : undefined} onClick={onToggle}>{inner}</button>
  ) : onClick ? (
    <button type="button" className="inset-head" aria-label={said} onClick={onClick}>{inner}</button>
  ) : (
    <div className="inset-head">{inner}</div>
  );
  return (
    <li className={`inset-row${open ? ' is-open' : ''}${wrap ? ' is-wrap' : ''}${className ? ` ${className}` : ''}`}>
      {head}
      {open && children && <div className="inset-body" id={`${id}body`}>{children}</div>}
      {error && <p className="inset-error" role="alert">{error}</p>}
    </li>
  );
}

export function InsetSwitch({ label, checked, onChange, error, disabled = false }) {
  return (
    <li className="inset-row">
      <label className="inset-head inset-switch">
        <span className="inset-label">{label}</span>
        <input type="checkbox" role="switch" checked={checked} disabled={disabled}
          onChange={(e) => onChange(e.target.checked)} />
      </label>
      {error && <p className="inset-error" role="alert">{error}</p>}
    </li>
  );
}

/* `options`: [[id, label], …]. */
export function InsetChoice({ label, options, value, onChange }) {
  return (
    <div className="inset-choice" role="group" aria-label={label}>
      {options.map(([id, words]) => (
        <button key={id} type="button" aria-pressed={value === id} onClick={() => onChange(id)}>{words}</button>
      ))}
    </div>
  );
}
