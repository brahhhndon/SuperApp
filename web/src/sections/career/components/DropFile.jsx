import { useRef, useState } from 'react';
import { career } from '../../../shared/api.js';

/**
 * A file, turned into text you can see before anything happens to it.
 *
 * Deliberately not an "import" button. What comes back goes into the box
 * beside it, and the ordinary accept step runs afterwards unchanged — which is
 * what makes taking a file safe at all. An extractor is exactly the kind of
 * thing that quietly returns a page of navigation furniture, and this app has
 * been caught by that once already.
 *
 * Goes through the shared client's `upload`, which passes FormData untouched.
 * The first version hand-wrote the URL because the client stringified every
 * body; `prefix.test.js` caught it, and the right fix was to teach the client
 * about multipart rather than to make this file an exception.
 */
export default function DropFile({ onText, label = 'Read a file', hint }) {
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');

  async function pick(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError('');
    setNote('');
    try {
      const form = new FormData();
      form.append('upload', file);
      const payload = await career.upload('/files/read', form);
      // The file too, for a caller that sends a PDF on as itself (FactsFrom's `pdf`).
      onText(payload.text, payload, file);
      setNote(payload.note || `${payload.filename} — ${payload.chars.toLocaleString()} characters.`);
    } catch (err) {
      setError(err.message || 'Could not read that file.');
    } finally {
      setBusy(false);
      // Cleared so choosing the same file twice fires change again — otherwise
      // a failed read cannot be retried without picking something else first.
      if (input.current) input.current.value = '';
    }
  }

  return (
    <div className="career-actions">
      <input
        ref={input}
        type="file"
        className="career-file"
        accept=".pdf,.docx,.txt,.md,.vtt,.srt"
        aria-label={label}
        disabled={busy}
        onChange={pick}
      />
      <span className="career-note">{busy ? 'Reading…' : hint}</span>
      {note && <span className="career-note">{note}</span>}
      {error && <span className="career-error">{error}</span>}
    </div>
  );
}
