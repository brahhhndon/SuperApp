/**
 * A shop rule's preview says which purchases it will leave alone (second review, M1): Amazon's grocery
 * deliveries and tips stay in Groceries whatever a rule for the shop says.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import RulePreview from './RulePreview.jsx';

const item = (id) => ({ id, date: '2026-10-22', name: 'Amazon', amount: 22.52, category: 'shopping',
  category_name: 'Shopping', account_name: 'Card', account_mask: '1234', account_owner: 'me' });

const show = (preview) => render(<RulePreview preview={preview} to="Gifts" onSave={vi.fn()} onCancel={vi.fn()} />);

describe('the rule preview', () => {
  it('says how many grocery deliveries and tips stay in Groceries', () => {
    show({ items: [item('a'), item('b')], would_change: 2, left_in_groceries: 5 });
    expect(screen.getByText(/5 Amazon grocery deliveries and tips stay in Groceries\./)).toBeTruthy();
  });

  it('says it in the singular for one', () => {
    show({ items: [item('a')], would_change: 1, left_in_groceries: 1 });
    expect(screen.getByText(/1 Amazon grocery delivery or tip stays in Groceries\./)).toBeTruthy();
  });

  it('says nothing when there are none, or the server does not say', () => {
    show({ items: [item('a')], would_change: 1, left_in_groceries: 0 });
    expect(screen.queryByText(/stay in Groceries|stays in Groceries/)).toBeNull();
    show({ items: [item('b')], would_change: 1 });
    expect(screen.queryByText(/stay in Groceries|stays in Groceries/)).toBeNull();
  });
});
