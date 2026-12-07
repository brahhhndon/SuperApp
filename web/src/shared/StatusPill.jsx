import Icon from './Icon.jsx';
import './status-pill.css';

/**
 * A status said in a word, with color as the second signal (DESIGN.md §6:
 * "Word plus color plus optional icon; never color alone").
 *
 * Tones are the fixed status scales, the same in every section, so "Free"
 * reads the same green in Date Night as "Paid" does anywhere else, and a
 * section's accent is never mistaken for a status:
 * - `good`: available, done, on hand.
 * - `info`: settled and yours, nothing to do (a booked night).
 * - `warning`: needs you soon (a drop inside the hour, a missed drop).
 * - `critical`: something failed.
 * - `neutral`: a plain fact (busy, maybe).
 *
 * - `accent`: the section's own "now" (Date Night's Be ready and Live, the
 *   spec's "Accent" treatment, 2026-11-14). Only beside a word that says
 *   which; never for a plain fact.
 *
 * `look` is the shape, a third signal for a status set larger than the tones
 * (Date Night's board, eight statuses): `tint` (the default), `outline`,
 * `dashed` (in doubt) and `fill` (the one to act on now).
 *
 * `icon` is an `Icon` name, drawn before the word and hidden from a screen
 * reader, which reads the word.
 */
export const TONES = ['good', 'info', 'warning', 'critical', 'neutral', 'accent'];
export const LOOKS = ['tint', 'outline', 'dashed', 'fill'];

export default function StatusPill({ tone = 'neutral', look = 'tint', icon, className, children }) {
  const t = TONES.includes(tone) ? tone : 'neutral';
  const l = LOOKS.includes(look) && look !== 'tint' ? ` look-${look}` : '';
  return (
    <span className={`status-pill is-${t}${l}${className ? ` ${className}` : ''}`}>
      {icon && <Icon name={icon} size={1} />}
      {children}
    </span>
  );
}
