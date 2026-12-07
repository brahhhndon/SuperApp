import { useEffect, useState } from 'react';
import { shortMoment } from '../../../shared/time.js';
import { api } from '../api.js';
import { personLabel } from '../people.js';

// The server's stamps are SQLite's UTC "2026-11-14 01:30:00".
const when = (stamp) => shortMoment(`${String(stamp || '').replace(' ', 'T')}Z`);

/**
 * Recently deleted (Nov 14 2026): a deleted recipe waits here 30 days, whole,
 * with its cook log, and Restore puts it back as it was. The partner sees the
 * recipes she added; the owner sees every one.
 */
export default function TrashSheet({ onRestore, onClose }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);

  useEffect(() => {
    let canceled = false;
    api.listTrash()
      .then((rows) => { if (!canceled) setItems(rows || []); })
      .catch((err) => { if (!canceled) setError(err.message); });
    return () => { canceled = true; };
  }, []);

  const restore = async (id) => {
    setBusy(id);
    try {
      const back = await onRestore(id);
      if (back) setItems((all) => all.filter((t) => t.id !== id));
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <p className="sheet-sub">Kept for 30 days, then gone for good.</p>
      {error ? <p className="emptyhint">Could not load them: {error}</p>
        : items === null ? <p className="emptyhint">Loading…</p>
          : items.length === 0 ? <p className="emptyhint">Nothing deleted in the last 30 days.</p>
            : (
              <ul className="trashlist">
                {items.map((t) => (
                  <li key={t.id}>
                    <span className="trashlist-title">{t.title || 'Untitled'}</span>
                    <span className="trashlist-when">
                      {when(t.deletedAt)}{t.deletedBy ? ` · ${personLabel(t.deletedBy)}` : ''}
                    </span>
                    <button type="button" className="btn" disabled={busy === t.id} onClick={() => restore(t.id)}>
                      {busy === t.id ? 'Restoring…' : 'Restore'}
                    </button>
                  </li>
                ))}
              </ul>
            )}
      <div className="sheet-actions"><button className="btn" onClick={onClose}>Close</button></div>
    </>
  );
}
