import { useState } from 'react';
import { readAccents, saveAccents, swatchFor } from '../../shared/accents.js';
import {
  SHARE_GRAY, SHARE_KEYS, cleanShares, shareOwner, withoutShares,
} from '../../shared/shareColors.js';
import { SWATCHES } from '../../shared/swatches.js';
import { OWNERS } from './lib.js';
import '../../shared/section-colors.css';
import './share-colors.css';

/**
 * Display › Section colors › Who paid colors (the owner, 2026-11-11: each of us
 * picks the colors of mine / the partner's / joint, on our own profile).
 *
 * Where it lives: with the other color choices, in the same sheet and the same
 * per-person saved set as the section colors (shared/accents.js, `/api/prefs/accents`),
 * so a pick is the person's own on every device and never moves the other's. A pick
 * paints at once through `saveAccents` (`--share-me`, `--share-partner`, `--share-both`
 * on `<html>`), so the sample bar here is the very color Who paid, Who saved and the
 * category bars draw, and the cards behind this sheet change as it is picked.
 *
 * Each row is a radio group: Default, twelve swatches and Gray. The chosen one carries a
 * check and a ring, never color alone, and the rows are named in words ("My accounts"):
 * the charts name every share too. A color another share already shows (its pick, or its
 * default's nearest swatch) is dimmed and refused: two shares of one color could not
 * be told apart. Every choice is a swatch's step 9 (or the neutral's), which the
 * palette generator solves to clear 3:1 on every surface in every theme.
 *
 * The rows are by person, not viewer: "My accounts" is the viewer's own whoever is
 * looking (lib.js OWNERS), and a default is the same assignment for both of us.
 */

const NAMES = Object.fromEntries([...SWATCHES.map((s) => [s.id, s.name]), [SHARE_GRAY, 'Gray']]);
const CHOICES = [...SWATCHES.map((s) => s.id), SHARE_GRAY];

// What each share shows with no choice, as a color and as the swatch it is nearest to.
const DEFAULT_COLOR = { 'share-me': 'var(--money-9)', 'share-partner': 'var(--info-9)', 'share-both': 'var(--neutral-8)' };
const colorOf = (choice) => (choice === SHARE_GRAY ? 'var(--neutral-9)' : `var(--swatch-${choice}-9)`);

export default function ShareColorsPicker({ initial, onSaved, save = saveAccents }) {
  const [shares, setShares] = useState(() => cleanShares(initial ?? readAccents()));
  const [note, setNote] = useState('');
  // The default of "mine" is Money's own color, which may itself have been recolored.
  const nearest = {
    'share-me': swatchFor(readAccents(), 'money'),
    'share-partner': 'sky',
    'share-both': SHARE_GRAY,
  };
  const effective = (key, from = shares) => from[key] || nearest[key];
  const rows = OWNERS.map((o) => ({ key: `share-${o.id}`, owner: o.id, name: o.accounts }));

  const commit = (next, said) => {
    setShares(next);
    setNote('');
    // Keep the section colors as this device has them now: the set is saved whole.
    save({ ...withoutShares(readAccents()), ...next })
      .then(() => { setNote(said); onSaved?.(next); })
      .catch(() => setNote('Saved on this device. The server did not answer; it will try again next time.'));
  };
  const pick = (key, choice) => {
    if (shares[key] === choice) return;
    const taker = rows.find((r) => r.key !== key && effective(r.key) === choice);
    if (taker) return;
    commit({ ...shares, [key]: choice }, 'Saved for every device.');
  };
  const backToDefault = (key) => {
    const next = { ...shares };
    delete next[key];
    commit(next, 'Saved for every device.');
  };
  const reset = () => commit({}, 'Back to the default colors.');

  return (
    <div className="section-colors share-colors">
      <div className="share-colors-head">
        <p className="section-colors-name">Who paid colors</p>
        <p className="section-colors-lede">
          For Who paid, Who saved and each category’s split in Money. Only on your own screens.
        </p>
        <div className="share-colors-sample" role="img"
          aria-label={`Sample: ${rows.map((r) => `${r.name} ${NAMES[effective(r.key)] || ''}`).join(', ')}`}>
          {SHARE_KEYS.map((key) => <span key={key} className={`share-colors-seg is-${shareOwner(key)}`} />)}
        </div>
      </div>
      {rows.map((row) => {
        const chosen = shares[row.key];
        return (
          <div key={row.key} className="section-colors-row" role="radiogroup" aria-label={`${row.name} color`}>
            <p className="section-colors-name">
              <span className={`share-colors-dot is-${row.owner}`} aria-hidden="true" />
              {row.name}
            </p>
            <div className="share-colors-default-row">
              <button type="button" role="radio" aria-checked={!chosen}
                aria-label={`${row.name}: the default color`}
                className={`btn share-colors-default${chosen ? '' : ' is-on'}`}
                onClick={() => backToDefault(row.key)}>
                <span className="share-colors-default-dot" aria-hidden="true" style={{ background: DEFAULT_COLOR[row.key] }} />
                Default
              </button>
            </div>
            <div className="section-colors-swatches">
              {CHOICES.map((id) => {
                const on = id === chosen;
                const taker = rows.find((r) => r.key !== row.key && effective(r.key) === id);
                return (
                  <button key={id} type="button" role="radio" aria-checked={on}
                    aria-disabled={taker ? 'true' : undefined}
                    aria-label={`${row.name}: ${NAMES[id]}${taker ? `, in use for ${taker.name}` : ''}`}
                    title={taker ? `${NAMES[id]}: in use for ${taker.name}` : NAMES[id]}
                    className={`section-colors-swatch${on ? ' is-on' : ''}${taker ? ' is-taken' : ''}`}
                    style={{ '--swatch': colorOf(id) }}
                    onClick={() => pick(row.key, id)}>
                    {on && <span className="section-colors-check" aria-hidden="true">✓</span>}
                  </button>
                );
              })}
            </div>
          </div>
        );
      })}
      <div className="section-colors-foot">
        <button type="button" className="btn btn-ghost" onClick={reset} disabled={!Object.keys(shares).length}>
          Reset to default colors
        </button>
        <p className="section-colors-note" role="status">{note}</p>
      </div>
    </div>
  );
}
