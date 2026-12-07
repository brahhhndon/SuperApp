import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router';
import { apiFetch } from './api.js';
import { deviceLabel } from './device.js';
import { isPartner } from './viewer.js';

export { deviceLabel };

let tabClientId = null;
export const HANDOFF_STATUS_EVENT = 'superapp:handoff-status';

/** Stable per-tab client ID so a device ignores its own handoff echo. */
export function clientId() {
  if (!tabClientId) {
    tabClientId = typeof globalThis.crypto?.randomUUID === 'function'
      ? globalThis.crypto.randomUUID()
      : `tab-${Math.random().toString(36).slice(2, 10)}`;
  }
  return tabClientId;
}

function reportSendStatus(message, error = false) {
  globalThis.dispatchEvent?.(new CustomEvent(HANDOFF_STATUS_EVENT, { detail: { message, error } }));
}

/** Beam the given app route to other open owner screens via SSE (toast-only arrival). */
export async function sendHandoff({ path, title = '', section = '' }) {
  if (isPartner() || !path) return { ok: false };
  try {
    const res = await apiFetch('/api/handoff', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        client_id: clientId(),
        path,
        title,
        section,
        device: deviceLabel(),
      }),
    }, { keep: false });
    if (!res.ok) {
      reportSendStatus('Could not send screen', true);
      return { ok: false, status: res.status };
    }
    reportSendStatus('Sent to your other screen');
    return res.json();
  } catch {
    reportSendStatus('Could not send screen', true);
    return { ok: false };
  }
}

/**
 * Pure presentation for `/__states` and tests: non-destructive toast
 * offering a 1-tap Open action whenever another screen beams a route.
 */
export function HandoffToastView({ pending = null, notice = '', onOpen, onDismiss }) {
  if (!pending && !notice) return null;
  const fromLabel = pending?.device ? `From your ${pending.device}` : 'From your other screen';
  return (
    <div className="handoff-toast" role="status" aria-live="polite">
      {pending ? (
        <>
          <span className="handoff-toast-text">
            {fromLabel}: <strong>{pending.title || pending.path}</strong>
          </span>
          <button type="button" className="btn btn-primary" onClick={() => onOpen?.(pending)}>
            Open
          </button>
          <button type="button" className="btn btn-ghost" onClick={onDismiss}>
            Dismiss
          </button>
        </>
      ) : (
        <span className="handoff-toast-text">{notice}</span>
      )}
    </div>
  );
}

/**
 * Listens for owner-only SSE `handoff` events in Shell.jsx.
 * Per Decision 2, remote handoffs NEVER auto-navigate: they always surface a
 * tap-to-open toast so the viewer stays in control.
 */
export default function HandoffHost() {
  const partner = isPartner();
  const navigate = useNavigate();
  const [pending, setPending] = useState(null);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    if (partner) return undefined;
    let timer = null;
    const onHandoff = (event) => {
      const detail = event?.detail;
      if (!detail?.path || detail.client_id === clientId()) return;
      setNotice('');
      setPending(detail);
    };
    const onStatus = (event) => {
      const message = event?.detail?.message;
      if (!message) return;
      setNotice(message);
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => setNotice(''), 3500);
    };
    globalThis.addEventListener?.('superapp:handoff', onHandoff);
    globalThis.addEventListener?.(HANDOFF_STATUS_EVENT, onStatus);
    return () => {
      if (timer) clearTimeout(timer);
      globalThis.removeEventListener?.('superapp:handoff', onHandoff);
      globalThis.removeEventListener?.(HANDOFF_STATUS_EVENT, onStatus);
    };
  }, [partner]);

  if (partner) return null;
  return (
    <HandoffToastView
      pending={pending}
      notice={notice}
      onOpen={(item) => {
        setPending(null);
        if (typeof globalThis.document?.startViewTransition === 'function') {
          globalThis.document.startViewTransition(() => navigate(item.path));
        } else {
          navigate(item.path);
        }
      }}
      onDismiss={() => setPending(null)}
    />
  );
}
