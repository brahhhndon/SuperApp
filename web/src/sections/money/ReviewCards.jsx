import { useSwipe } from '../../shared/useSwipe.js';
import { accountLine, shortDate, txAmount, txName } from './lib.js';

/**
 * Need you, one at a time (roadmap X3; YNAB's Card Mode, Sep–Oct 2026): a
 * card for the newest guess still waiting, with what Claude guessed and why,
 * and three answers. Approve accepts the guess as it stands (POST
 * /review/accept, with Undo under the list); Change opens the purchase at
 * its category; Skip leaves it for later this visit. A swipe right on the
 * card approves and a swipe left skips: each has its button (P6), and the
 * buttons stay put as the cards change, so a thumb can tap through.
 *
 * "Approve this shop" (2026-11-10) approves it and the shop's other guesses in
 * that category, earlier and later, with Undo for all of it.
 *
 * `queue`: the guesses still waiting, the one to show first first.
 * `toGo`: how many need you in all, past the pages read.
 * `more` and `onMore`: the next page of Need you, when this one runs out.
 */
export default function ReviewCards({
  queue, toGo, more, onMore, onApprove, onApproveShop, onChange, onSkip, onDone, busy = '',
}) {
  const tx = queue[0];
  const swipe = useSwipe({
    onLeft: () => tx && onSkip(tx),
    onRight: () => tx?.category && onApprove(tx),
  });

  if (!tx) {
    return (
      <div className="money-onecard" role="group" aria-label="One at a time">
        <p className="money-dim" role="status">
          {more ? 'That’s all of this page.' : 'Nothing left to look over here.'}
        </p>
        <div className="money-actions">
          {more && <button type="button" className="btn btn-primary" onClick={onMore}>Read the next 25</button>}
          <button type="button" className="btn" onClick={onDone}>Show the list</button>
        </div>
      </div>
    );
  }

  const guess = tx.category_name || '';
  return (
    <div className="money-onecard" role="group" aria-label="One at a time">
      <p className="money-dim">{toGo.toLocaleString('en-US')} to go</p>
      {/* The card's words are read when it changes, so each answer is heard. */}
      <div className="money-onecard-body" {...swipe} aria-live="polite" aria-atomic="true">
        <p className="money-onecard-top">
          <span className="money-row-name">{txName(tx)}</span>
          <span className={`money-big-2${Number(tx.amount) < 0 ? ' money-in' : ''}`}>{txAmount(tx.amount)}</span>
        </p>
        <p className="money-row-sub">{shortDate(tx.date)} · {accountLine(tx.account_name, tx.account_mask, tx.account_owner)}</p>
        <p className="money-onecard-guess">
          {!guess ? 'No guess yet: choose a category.'
            : <>{tx.category_source === 'claude' ? 'Claude’s guess' : 'Sorted as'}: <strong>{guess}</strong></>}
        </p>
        {/* Why, when it isn't Claude's: "Your rule, flagged to look over". */}
        {tx.category_reason && guess && tx.category_source !== 'claude' && <p className="money-why">{tx.category_reason}</p>}
      </div>
      <div className="money-actions">
        {/* `busy`: an Approve still waiting (Activity's useBusy): a second one waits for it (review Nov 20). */}
        <button type="button" className="btn btn-primary" disabled={!guess || Boolean(busy)}
          aria-busy={busy === 'approve' || undefined} onClick={() => onApprove(tx)}>
          {busy === 'approve' ? 'Saving…' : 'Approve'}
        </button>
        {onApproveShop && tx.kind === 'spend' && (
          <button type="button" className="btn" disabled={!guess || Boolean(busy)} onClick={() => onApproveShop(tx)}>Approve this shop</button>
        )}
        <button type="button" className="btn" onClick={() => onChange(tx)}>Change</button>
        <button type="button" className="btn" onClick={() => onSkip(tx)}>Skip</button>
      </div>
      <p className="money-dim money-small">Swipe the card right to approve, left to skip.</p>
    </div>
  );
}
