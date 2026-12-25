import { useCallback, useRef, useState } from 'react';
import Sheet from '../../shared/Sheet.jsx';
import { shortDate } from './lib.js';

/**
 * Which bank a sign-in is, when Money can't tell (apps/money/relink.py): one connected before, whose
 * history carries on, or a separate one. `choose` goes to openLink and resumeLink as `onChoose`: it
 * resolves to the connection's id or 'new', or to null when the sheet is closed, and nothing is connected.
 */
export default function useSameBank() {
  const [ask, setAsk] = useState(null);
  const settle = useRef(null);
  const choose = useCallback((question) => new Promise((resolve) => {
    settle.current = resolve;
    setAsk(question);
  }), []);
  const answer = (choice) => {
    setAsk(null);
    settle.current?.(choice);
    settle.current = null;
  };
  const sheet = (
    <Sheet open={!!ask} onClose={() => answer(null)} title="Is this the same bank?" titleId="money-same-bank" scope="section-money">
      {ask && (
        <div className="money-stack">
          <p>{ask.message}</p>
          <ul className="money-rows">
            {ask.options.map((o) => (
              <li className="money-row money-row-wrap" key={o.login_id}>
                <span className="money-row-main">
                  <span className="money-row-name">{o.name}</span>
                  <span className="money-row-sub">{o.accounts.map((a) => `${a.name}${a.mask ? ` ••${a.mask}` : ''}`).join(', ')}</span>
                  <span className="money-row-sub">{o.purchases} {o.purchases === 1 ? 'purchase' : 'purchases'}{o.last ? `, the last on ${shortDate(o.last)}` : ''}</span>
                </span>
                <span className="money-actions">
                  <button type="button" className="btn btn-primary" onClick={() => answer(o.login_id)}>Carry on this one</button>
                </span>
              </li>
            ))}
          </ul>
          <div className="money-actions">
            <button type="button" className="btn" onClick={() => answer('new')}>It is a separate bank</button>
          </div>
        </div>
      )}
    </Sheet>
  );
  return [sheet, choose];
}
