/**
 * A fold opens on the first tap, even when React runs its effects late (Nov 19). useFold reads a
 * shared store through useSyncExternalStore, which starts listening in an effect after the commit.
 * On a busy machine that effect ran after Testing Library had found the button, so the tap changed
 * the store with no one listening and the fold stayed shut: money/taxYear and money/insights failed
 * this way, the button still aria-expanded="false".
 *
 * Runs in the late-effects run (vitest.late.config.js), where this ordering happens every time.
 * Without the fix in folds.js it fails there 3 times in 3.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { useEffect, useState } from 'react';
import { describe, expect, it } from 'vitest';
import Fold from './Fold.jsx';

function Screen() {
  const [data, setData] = useState(null);
  useEffect(() => { Promise.resolve('x').then(setData); }, []);
  if (!data) return null;
  return <Fold id="test:late-fold" title="Tax year" defaultOpen={false}><p>Inside the fold</p></Fold>;
}

describe('Fold', () => {
  it('opens on the first tap when React runs its effects late', async () => {
    render(<Screen />);
    fireEvent.click(await screen.findByRole('button', { name: 'Tax year' }));
    expect(screen.getByRole('button', { name: 'Tax year' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Inside the fold')).toBeTruthy();
  });
});
