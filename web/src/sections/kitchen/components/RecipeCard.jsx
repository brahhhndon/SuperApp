import { statusClass, stars, fmtTime, computeCoverage, coverageWords } from '../utils.js';
import RecipeCover from './RecipeCover.jsx';

export default function RecipeCard({ recipe: r, onOpen, onToggleFav, pantry }) {
  const diffClass = r.difficulty === 'Hard' ? 'diff-hard' : r.difficulty === 'Medium' ? 'diff-medium' : 'diff-easy';
  const isIdeaOnly = !r.ingredients && !r.instructions;
  const coverage = computeCoverage(r, pantry);
  const totalMin = (r.prepTime || 0) + (r.cookTime || 0);

  return (
    // The card is not itself a button. It was (`role="button"` on the div),
    // with the favorite button inside it, and a button inside a button is
    // two controls a screen reader cannot tell apart (axe: nested-interactive).
    // Now the title is the button, and its ::after stretches over the whole
    // card, so a tap anywhere still opens the recipe; the favorite sits above
    // that layer.
    <div className={`card ${statusClass(r.status)}`}>
      <button
        type="button"
        className={`favbtn ${r.fav ? 'on' : ''}`}
        aria-label={r.fav ? 'Remove favorite' : 'Mark as favorite'}
        aria-pressed={r.fav}
        onClick={() => onToggleFav(r.id)}
      >
        {r.fav ? '♥' : '♡'}
      </button>

      <RecipeCover recipe={r} variant="card" />

      {/* Editorial cover band: category & active time. */}
      {(r.cat || totalMin > 0) && (
        <div className="card-kicker">
          {r.cat && <span className="card-kicker-cat">{r.cat}</span>}
          {totalMin > 0 && <span className="card-kicker-time">{fmtTime(totalMin)}</span>}
        </div>
      )}

      {/* Top block: flows naturally, same starting position on every card. */}
      {/* h2: the cards sit straight under the page's h1 (axe: heading-order). */}
      <h2>
        <button type="button" className="card-open" onClick={() => onOpen(r.id)}>{r.title}</button>
      </h2>
      <div className="meta">
        <span>{r.status}</span><span className="dot">/</span>
        <span>{r.cuisine}</span>
        {r.protein && r.protein !== 'n/a' && <><span className="dot">/</span><span>{r.protein}</span></>}
        {/* Array.isArray, not just truthy-and-length: a string passes
            `.length > 0` and then throws on `.join`, and a card that throws
            takes the whole grid with it — the page renders empty, not
            partially. Equipment is a list from the API today, but recipes here
            are also written by a model and edited by hand. */}
        {Array.isArray(r.equipment) && r.equipment.length > 0
          && <><span className="dot">/</span><span>{r.equipment.join(' + ')}</span></>}
      </div>
      {(r.rating > 0 || r.timeSaver || isIdeaOnly) && (
        <div className="card-tags">
          {r.rating > 0 && <span className="stars">{stars(r.rating)}</span>}
          {r.timeSaver && <span>⏱ tip</span>}
          {isIdeaOnly && <span>○ idea only</span>}
        </div>
      )}

      {/* Bottom block: pinned to the card's bottom edge, same position on every
          card in a row regardless of how tall the top block above it is. */}
      <div className="card-bottom">
        <div className="times">
          Prep <b>{fmtTime(r.prepTime)}</b> · Cook <b>{fmtTime(r.cookTime)}</b>
          {r.passiveTime ? <> · Wait <b>{fmtTime(r.passiveTime)}</b></> : null}
        </div>
        {coverage && (
          <div className="coverage" title={`${coverage.have} of ${coverage.total} ingredients on hand`}>
            <div className="matchbar"><span style={{ width: `${coverage.pct}%` }} /></div>
            <span className="coverage-label">{coverageWords(coverage)}</span>
          </div>
        )}
        <div className="card-final">
          {r.difficulty ? <span className={`diffpill ${diffClass}`}>{r.difficulty}</span> : <span />}
          <span className="serves">{r.servings ? `Serves ${r.servings}` : ''}</span>
        </div>
      </div>
    </div>
  );
}
