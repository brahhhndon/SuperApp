import { useContext, useState } from 'react';
import { trip as api } from '../../shared/api.js';
import { TripConfigContext } from './tripConfig.js';
import { FxContext, dollars } from './money.js';
import { Chip, Fold } from './parts.jsx';
import { asJpeg } from '../../shared/photo.js';

/**
 * Read a menu (phase 4.10): a photo of a menu in, the dishes in English beside
 * the Spanish and each price in pesos and dollars out.
 *
 * Read by Gemini (a menu is public, so the free tier may see it), and shown as
 * the model's reading, dimmer and labeled: a misread "$180" is the one error
 * here that costs money, so the card says to check the price on the menu. The
 * photo is shrunk on the phone before it goes, and the server keeps nothing.
 */

const LONGEST_SIDE = 1800;

/** A phone photo (often 4–8 MB, sometimes HEIC) as a ~400 kB JPEG the model reads as well (shared/photo.js). */
export function shrink(file, longest = LONGEST_SIDE) {
  return asJpeg(file, longest, 'menu.jpg');
}

/** Rows grouped under their menu headings, in the order printed. */
export function bySection(items) {
  const groups = [];
  for (const item of items) {
    const last = groups[groups.length - 1];
    if (last && last.section === item.section) last.items.push(item);
    else groups.push({ section: item.section, items: [item] });
  }
  return groups;
}

export function MenuList({ result, rate, symbol = 'MX$', quote = 'US$', lang }) {
  if (!result.items.length) {
    return <p className="trip-dim">No dishes found in that photo. Try again closer, with the whole page in the frame.</p>;
  }
  return (
    <section className="trip-menu" aria-label="The menu, read">
      <p className="trip-ai-note">
        <Chip tone="quiet">AI</Chip> Read by {result.model}. Check prices on the menu before you order.
      </p>
      {result.partial && (
        <p className="trip-ai-note">
          <Chip tone="warning">Not all of it</Chip> This menu is longer than one reading holds. For the rest, take a
          photo of that part.
        </p>
      )}
      {bySection(result.items).map((group, g) => (
        <div key={g}>
          {group.section && <h3 className="trip-menu-section">{group.section}</h3>}
          <ul className="trip-menu-items">
            {group.items.map((item, i) => (
              <li key={i} className="trip-menu-item">
                <p className="trip-menu-name">
                  <span className="trip-menu-original" lang={lang}>{item.original}</span>
                  {item.price != null && (
                    <span className="trip-menu-price">
                      {symbol}{item.price.toLocaleString('en-US')}{rate ? ` · ≈${dollars(item.price, rate, quote)}` : ''}
                    </span>
                  )}
                </p>
                {item.english && <p className="trip-menu-english">{item.english}</p>}
                {item.ask && <p className="trip-menu-ask"><Chip tone="warning">Ask</Chip> {item.ask}</p>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}

export default function MenuCard() {
  const fx = useContext(FxContext);
  const { isDefault, spanish } = useContext(TripConfigContext);
  // The dishes are in the language of the place: marked Spanish only for Mexico City's trip, left unmarked for another
  // (the plan does not say the language), so a screen reader does not read French in a Spanish voice (review M5).
  const lang = isDefault || spanish ? 'es' : undefined;
  const reading = fx?.quote && fx.quote !== 'US$' ? fx.quote : 'dollars';
  const [state, setState] = useState('idle');     // idle | reading | done
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');

  const read = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';                       // the same photo can be chosen again
    if (!file) return;
    setState('reading');
    setError('');
    try {
      const form = new FormData();
      form.append('photo', await shrink(file));
      setResult(await api.upload('/menu', form));
      setState('done');
    } catch (err) {
      setError(err.message || 'The menu could not be read.');
      setState(result ? 'done' : 'idle');
    }
  };

  return (
    <Fold id="menu" title="Read a menu"
      aside={<span className="trip-meta">Photo → dishes in English</span>}>
      <p className="trip-dim">
        Take a photo of the menu, or choose one. The dishes come back in English with each price in {reading}.
      </p>
      <div className="trip-actions">
        <label className={`btn btn-primary${state === 'reading' ? ' is-busy' : ''}`}>
          {state === 'reading' ? 'Reading the menu…' : result ? 'Read another menu' : 'Take or choose a photo'}
          <input className="visually-hidden" type="file" accept="image/*" onChange={read}
            disabled={state === 'reading'} aria-label="A photo of the menu" />
        </label>
      </div>
      {error && <p className="trip-meta" role="alert">{error}</p>}
      {result && <MenuList result={result} rate={fx?.rate} symbol={fx?.symbol} quote={fx?.quote} lang={lang} />}
    </Fold>
  );
}
