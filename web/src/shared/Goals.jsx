import Icon from './Icon.jsx';
import './goals.css';

/**
 * The weekly goals, as Today and the review show them: "2 of 3", a check when
 * met, and nothing ever about last week. With `onTarget`, each target can be
 * nudged up or down.
 *
 * Its own module so Today can show the goals without the review: Review.jsx
 * is a lazy route, and while this lived there every screen downloaded the
 * whole review (11 kB of the shell's minified code).
 */
export function GoalsStrip({ goals, onTarget }) {
  if (!goals?.length) return null;
  return (
    <ul className="goals" aria-label="Goals">
      {goals.map((g) => (
        <li key={g.id} className={`goal${g.met ? ' is-met' : ''}`}>
          <span className="goal-label">{g.label}</span>
          <span className="goal-count">
            <strong>{g.count}</strong> of {g.target}
            <span className="goal-period"> {g.period}</span>
          </span>
          {g.met && <span className="goal-met"><Icon name="check" size={1} /> Goal met</span>}
          {onTarget && (
            <span className="goal-adjust">
              <button type="button" aria-label={`Lower the ${g.label.toLowerCase()} goal`} disabled={g.target <= 1}
                onClick={() => onTarget(g.id, g.target - 1)}><Icon name="minus" /></button>
              <button type="button" aria-label={`Raise the ${g.label.toLowerCase()} goal`}
                onClick={() => onTarget(g.id, g.target + 1)}><Icon name="plus" /></button>
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}
