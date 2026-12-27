import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { api } from '../sections/kitchen/api.js';
import { LATELY_DAYS, dinnersForTonight, minutesToTable } from '../sections/kitchen/suggest.js';
import { fmtTime, needToBuy } from '../sections/kitchen/utils.js';
import { addDays, iso } from '../sections/kitchen/week.js';
import { useBusy } from './useBusy.js';
import { viewerStorage } from './viewer.js';
import './dinner-card.css';

/**
 * One dinner for tonight, on a Today with no meal, night out or trip.
 *
 * Choosing is the hard part (usability review, Dec 27 2026). It offers one of the viewer's own,
 * by the rules This week suggests with (kitchen/suggest.js), and saves
 * nothing until "Cook this tonight", which has an Undo. Meal plans made
 * without asking stay out of scope (docs/PRODUCT.md).
 */
const KEY = 'today.dinner.not';

const saidNo = (date) => { try { return viewerStorage()?.getItem(KEY) === date; } catch { return false; } };
const keepNo = (date) => {
  try {
    if (date) viewerStorage()?.setItem(KEY, date);
    else viewerStorage()?.removeItem(KEY);
  } catch { /* it asks again next time */ }
};

export function DinnerCardView({ recipe, toBuy = null, more = false, busy = '', error = '', onCook, onAnother, onNo }) {
  const minutes = minutesToTable(recipe);
  const facts = [
    minutes > 0 && `${fmtTime(minutes)} start to finish`,
    toBuy !== null && (toBuy ? `${toBuy} ${toBuy === 1 ? 'thing' : 'things'} to buy` : 'nothing to buy'),
  ].filter(Boolean).join(' · ');
  return (
    <div className="dinner-card">
      <h2 className="dinner-card-kicker">Dinner tonight?</h2>
      <div aria-live="polite">
        <p className="dinner-card-title"><Link to={`/kitchen?open=${encodeURIComponent(recipe.id)}`}>{recipe.title}</Link></p>
        {facts && <p className="dinner-card-facts">{facts}</p>}
      </div>
      {error && <p className="today-error" role="alert">{error}</p>}
      <div className="dinner-card-actions">
        <button type="button" className="btn btn-primary" disabled={Boolean(busy)} aria-busy={busy === 'cook' || undefined} onClick={onCook}>
          {busy === 'cook' ? 'Planning…' : 'Cook this tonight'}
        </button>
        {more && <button type="button" className="btn" disabled={Boolean(busy)} onClick={onAnother}>Another</button>}
        <button type="button" className="btn btn-ghost" disabled={Boolean(busy)} onClick={onNo}>Not tonight</button>
      </div>
    </div>
  );
}

/** `date` is today; `onChanged` reads the day again; `say(text, undo)` is Today's status line. */
export default function DinnerCard({ date, onChanged, say }) {
  const [box, setBox] = useState(null);             // { dinners, pantry } once read
  const [at, setAt] = useState(0);
  const [no, setNo] = useState(() => saidNo(date));
  const [error, setError] = useState('');
  const { busy, run } = useBusy();

  useEffect(() => {
    if (no) return undefined;
    let live = true;
    const now = new Date();
    Promise.all([
      api.listRecipes(), api.getPantry(),
      // Without it a dinner may repeat sooner; it is still a dinner.
      api.listPlanned(iso(addDays(now, -LATELY_DAYS)), iso(addDays(now, -1))).catch(() => []),
    ]).then(([recipes, pantry, before]) => {
      if (!live || !Array.isArray(recipes)) return;
      const recent = (Array.isArray(before) ? before : []).map((m) => m.recipeId).filter(Boolean);
      setBox({ dinners: dinnersForTonight({ recipes, pantry, recent, now }), pantry });
    }, () => { /* an offer, not the day: Today says what it knows without it */ });
    return () => { live = false; };
  }, [no]);

  if (no || !box?.dinners.length) return null;
  const { dinners, pantry } = box;
  const recipe = dinners[at % dinners.length];
  const toBuy = recipe.ingredients
    ? needToBuy(recipe, [...(pantry?.veg || []), ...(pantry?.protein || [])], pantry?.pantry || []).length
    : null;

  const cook = () => run('cook', async () => {
    setError('');
    try {
      const meal = await api.planMeal({ date, recipeId: recipe.id, title: recipe.title });
      const undo = async () => {
        try {
          await api.unplanMeal(meal.id);
          say('Taken off tonight');
        } catch (err) {
          say(err?.message || 'Could not take it off tonight', undo);
        }
        await onChanged();
      };
      say(`${recipe.title} is on for tonight`, undo);
      await onChanged();
    } catch (err) {
      setError(err?.message || 'Could not plan that');
    }
  });
  const notTonight = () => {
    keepNo(date);
    setNo(true);
    say('No dinner idea tonight', () => { keepNo(''); setNo(false); });
  };

  return (
    <DinnerCardView recipe={recipe} toBuy={toBuy} more={dinners.length > 1} busy={busy} error={error}
      onCook={cook} onAnother={() => { setError(''); setAt((n) => n + 1); }} onNo={notTonight} />
  );
}
