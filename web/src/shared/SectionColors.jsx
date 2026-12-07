import { Suspense, lazy, useState } from 'react';
import { readAccents, saveAccents, swatchFor } from './accents.js';
import { cleanShares, withoutShares } from './shareColors.js';
import { canSee } from './viewer.js';
import { SECTIONS } from './sections.js';
import Sheet from './Sheet.jsx';
import { DEFAULT_SWATCH, SWATCHES } from './swatches.js';
import './section-colors.css';

const PICKABLE = SECTIONS.filter((s) => s.id in DEFAULT_SWATCH);
// Money's share colors share this sheet and this saved set; loaded with the sheet, not the shell.
const ShareColorsPicker = lazy(() => import('../sections/money/ShareColors.jsx'));

/**
 * Display › Section colors: one row of swatches per section.
 *
 * Each row is a radio group, so a screen reader hears "Date Night color,
 * Teal, selected, 7 of 12", and the chosen swatch carries a check as well as
 * a ring, so it is never shown by color alone. A pick paints at once, on this
 * device and then the server; a failed save says so and keeps the pick here.
 */
export function SectionColorsPicker({ initial, onSaved, save = saveAccents }) {
  const [accents, setAccents] = useState(() => initial ?? readAccents());
  const [note, setNote] = useState('');

  const pick = (section, swatch) => {
    // The share colors are saved in this set too: keep the device's current ones, whoever set them.
    const next = { ...withoutShares(accents), [section]: swatch, ...cleanShares(readAccents()) };
    setAccents(next);
    setNote('');
    save(next).then(() => { setNote('Saved for every device.'); onSaved?.(next); })
      .catch(() => setNote('Saved on this device. The server did not answer; it will try again next time.'));
  };

  const reset = () => {
    const kept = cleanShares(readAccents());             // "each section's own" leaves Money's share colors as chosen
    setAccents(kept);
    save(kept).then(() => setNote('Back to each section’s own color.'))
      .catch(() => setNote('Reset on this device. The server did not answer.'));
  };

  return (
    <div className="section-colors">
      {PICKABLE.map((section) => {
        const current = swatchFor(accents, section.id);
        return (
          <div key={section.id} className="section-colors-row" role="radiogroup"
            aria-label={`${section.name} color`}>
            <p className="section-colors-name">
              <span className="section-colors-dot" style={{ background: `var(--swatch-${current}-9)` }} aria-hidden="true" />
              {section.name}
            </p>
            <div className="section-colors-swatches">
              {SWATCHES.map((s) => {
                const on = s.id === current;
                return (
                  <button key={s.id} type="button" role="radio" aria-checked={on}
                    aria-label={`${s.name}${s.id === DEFAULT_SWATCH[section.id] ? ' (its own)' : ''}`}
                    title={s.name}
                    className={`section-colors-swatch${on ? ' is-on' : ''}`}
                    style={{ '--swatch': `var(--swatch-${s.id}-9)` }}
                    onClick={() => pick(section.id, s.id)}>
                    {on && <span className="section-colors-check" aria-hidden="true">✓</span>}
                  </button>
                );
              })}
            </div>
          </div>
        );
      })}
      <div className="section-colors-foot">
        <button type="button" className="btn btn-ghost" onClick={reset}>Use each section’s own</button>
        <p className="section-colors-note" role="status">{note}</p>
      </div>
    </div>
  );
}

export default function SectionColors({ open, onClose }) {
  return (
    <Sheet open={open} onClose={onClose} title="Section colors" titleId="section-colors-title"
      head={<p className="section-colors-lede">The same on every device. Each one stays readable in light and dark.</p>}>
      <SectionColorsPicker />
      {canSee('money') && <Suspense fallback={null}><ShareColorsPicker /></Suspense>}
    </Sheet>
  );
}
