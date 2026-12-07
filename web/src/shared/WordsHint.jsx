import './filters.css';

/**
 * What a search typed in words would set, before it is set: "Understood:
 * Casual · Thai · $ or $$ · Wednesday", and a button to use it (shared/words.js).
 * Nothing changes until the tap (CLAUDE.md rule 7), and the typed text stays a
 * plain search until then.
 *
 * heard:   a section's `understand()` result, { set, said } or null
 * onApply: (set) => set those filters
 *
 * Given the whole result rather than a callback reading it: the React
 * Compiler evaluates `heard.set` in a parent's inline arrow while rendering,
 * which threw whenever nothing was understood (heard = null).
 */
export default function WordsHint({ heard, onApply }) {
  const said = heard?.said;
  if (!said?.length) return null;
  return (
    <div className="words-hint">
      <p className="words-said">
        <span className="words-label">Understood:</span>{' '}
        {said.join(' · ')}
      </p>
      <button type="button" className="btn" onClick={() => onApply(heard.set)}>Use these filters</button>
    </div>
  );
}
