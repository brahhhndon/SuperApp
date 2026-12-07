import InfoHint from '../../shared/InfoHint.jsx';

/**
 * Money's words, explained where they are shown (2026-12-07, after Claude's own Personal Finance:
 * "explains any term that's new to you"). A label with a `?` beside it opens the plain-words meaning
 * (the shared InfoHint: Escape and a tap outside close it, focus returns to the `?`). Ask Money says
 * the same in passing (apps/money/agent.py, its system prompt).
 */
export const TERMS = {
  apr: {
    title: 'APR',
    body: 'The annual percentage rate: the yearly interest rate on a balance you carry from month to month. '
      + 'Pay a card’s statement in full by its due date and most cards charge no interest on purchases.',
  },
  statement: {
    title: 'Statement balance',
    body: 'What you owed when the card’s monthly statement was made. Paying it in full by the due date '
      + 'usually means no interest. Purchases since then are on the next one.',
  },
  minimum: {
    title: 'Minimum payment',
    body: 'The least you can pay by the due date without a late fee. What’s left after it keeps '
      + 'charging interest at the APR.',
  },
  interest: {
    title: 'Interest',
    body: 'What the bank charged for a balance carried past a due date, added up from the statements it '
      + 'shared this year.',
  },
  limitUsed: {
    title: 'Limit used',
    body: 'How much of the card’s credit limit the balance takes up. Credit scores tend to favor using less of it.',
  },
  costBasis: {
    title: 'What you paid (cost basis)',
    body: 'What you paid for what you still hold. Gains and losses are measured against it.',
  },
  unrealized: {
    title: 'Unrealized gain or loss',
    body: 'How much what you still hold has gone up or down against what you paid for it. It’s only on '
      + 'paper until you sell.',
  },
  realized: {
    title: 'Realized gain or loss',
    body: 'Gain or loss locked in by selling, against what you paid. A realized gain can be taxed in the '
      + 'year you sell.',
  },
};

/** A label with its meaning a tap away: `<Term id="apr">Rate (APR)</Term>`. */
export function Term({ id, children }) {
  const term = TERMS[id];
  if (!term) return children;
  return (
    <>
      {children}
      <InfoHint label={`What “${term.title}” means`} title={term.title} align="start">
        <p>{term.body}</p>
      </InfoHint>
    </>
  );
}
