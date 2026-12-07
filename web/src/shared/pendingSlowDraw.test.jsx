/**
 * The wait never appears after the data has drawn (Nov 19). When drawing the data took past
 * SHOW_AFTER_MS, the show timer fired between React's commit and its effect cleanup, and the
 * screen swapped its fresh data for <Pending> for STAY_AT_LEAST_MS. A tap in that gap landed
 * on a button that was gone (money/periods.test.jsx failed this way under load).
 */
import { render, screen } from '@testing-library/react';
import { useEffect, useLayoutEffect, useState } from 'react';
import { describe, expect, it } from 'vitest';
import Pending, { SHOW_AFTER_MS, usePending } from './Pending.jsx';

// What each commit drew, in order: 'wait', 'data' or 'blank'.
const drawn = [];

function Slow() {
  // Drawing the data is slow: this commit takes past SHOW_AFTER_MS.
  useLayoutEffect(() => {
    const end = performance.now() + SHOW_AFTER_MS + 80;
    while (performance.now() < end) { /* busy */ }
  }, []);
  return <button type="button">Ready</button>;
}

function Screen() {
  const [data, setData] = useState(null);
  const waiting = usePending(!data);
  useEffect(() => { Promise.resolve('x').then(setData); }, []);
  const showing = !data || waiting ? (waiting ? 'wait' : 'blank') : 'data';
  useLayoutEffect(() => { drawn.push(showing); });
  if (showing === 'wait') return <Pending label="Reading" />;
  return showing === 'data' ? <Slow /> : null;
}

describe('usePending', () => {
  it('never shows the wait once the data has drawn, however slow the drawing was', async () => {
    render(<Screen />);
    await screen.findByRole('button', { name: 'Ready' });
    await new Promise((ok) => setTimeout(ok, SHOW_AFTER_MS + 100));
    expect(drawn.slice(drawn.indexOf('data'))).not.toContain('wait');
    expect(screen.getByRole('button', { name: 'Ready' })).toBeTruthy();
  });
});
