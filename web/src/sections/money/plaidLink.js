import { money } from '../../shared/api.js';
import { viewerStorage } from '../../shared/viewer.js';

/**
 * Plaid's connect window, loaded only when a bank is being connected.
 *
 * Plaid requires its own script for this (it is the bank sign-in, and it is
 * the reason SuperApp never sees a bank password), so it is fetched from
 * Plaid's address on the tap that needs it and at no other time: a visit to
 * Money that connects nothing never loads it.
 *
 * On a Mac the bank opens in a pop-up and needs nothing more. On the phone a
 * bank that signs in with OAuth (Amex, Capital One, Schwab) leaves the app and
 * comes back to PLAID_REDIRECT_URI (the Money page's address, /money), which the
 * server sends with the token. The page loads fresh there with `?oauth_state_id=`,
 * so the token and what was being connected are kept on this device before the
 * window opens, and Money's start finishes the connection (resumeLink) with
 * Plaid's `receivedRedirectUri`. That round trip is the one thing to try on the
 * device (the Money doc's Build tab).
 */
const SCRIPT = 'https://cdn.plaid.com/link/v2/stable/link-initialize.js';

let loading = null;

export function loadPlaid(doc = globalThis.document) {
  if (globalThis.Plaid) return Promise.resolve(globalThis.Plaid);
  if (!loading) {
    loading = new Promise((resolve, reject) => {
      const tag = doc.createElement('script');
      tag.src = SCRIPT;
      tag.async = true;
      tag.onload = () => (globalThis.Plaid ? resolve(globalThis.Plaid) : reject(new Error('Plaid did not load.')));
      tag.onerror = () => {
        loading = null;
        reject(new Error('Could not reach Plaid. Check the connection and try again.'));
      };
      doc.head.appendChild(tag);
    });
  }
  return loading;
}

// What a connect window was opened for, kept across a bank's OAuth redirect (review Nov 15):
// the link token and the connection, for half an hour, in this person's storage.
const RETURN_KEY = 'money.plaid-return';
const RETURN_FOR_MS = 30 * 60 * 1000;

function storage() {
  try {
    return viewerStorage() || null;
  } catch {
    return null;
  }
}

function remember(entry) {
  try {
    storage()?.setItem(RETURN_KEY, JSON.stringify({ ...entry, at: Date.now() }));
  } catch {
    // Without storage only an OAuth bank's return is lost; the pop-up still works.
  }
}

function forget() {
  try {
    storage()?.removeItem(RETURN_KEY);
  } catch {
    // Nothing kept, then.
  }
}

function remembered(now = Date.now()) {
  try {
    const entry = JSON.parse(storage()?.getItem(RETURN_KEY) || 'null');
    return entry?.token && now - Number(entry.at || 0) < RETURN_FOR_MS ? entry : null;
  } catch {
    return null;
  }
}

/** Whether this address is a bank's OAuth sign-in coming back to Money. */
export function returningFromBank(search = globalThis.location?.search || '') {
  return new URLSearchParams(search).has('oauth_state_id');
}

function run(Plaid, { token, kind, loginId, onDone, onChoose, receivedRedirectUri }) {
  return new Promise((resolve, reject) => {
    const handler = Plaid.create({
      token,
      ...(receivedRedirectUri ? { receivedRedirectUri } : {}),
      onSuccess: async (publicToken, metadata) => {
        forget();
        try {
          let said = '';
          if (!loginId) {
            const signIn = {
              public_token: publicToken,
              kind,
              institution: metadata?.institution || {},
              // What Plaid's window says of each account, so the server can tell a bank already
              // connected, or one connected before, before it makes a second connection.
              accounts: (metadata?.accounts || []).map((a) => ({ id: a.id, name: a.name, mask: a.mask, type: a.type, subtype: a.subtype })),
            };
            let got = await money.post('/link/exchange', signIn);
            if (got?.ask) {
              const choice = await onChoose?.(got.ask);
              if (choice == null) {
                resolve(false);
                return;
              }
              got = await money.post('/link/exchange', { ...signIn, choice });
            }
            said = got?.message || '';
          }
          await onDone?.();
          resolve(said || true);
        } catch (err) {
          reject(err);
        } finally {
          handler.destroy?.();
        }
      },
      onExit: (err, metadata) => {
        forget();
        handler.destroy?.();
        // With the number Plaid's support asks for (plaid.com/docs/link/web/).
        const reference = metadata?.link_session_id || metadata?.request_id;
        if (err?.display_message || err?.error_message) {
          reject(new Error(`${err.display_message || err.error_message}${reference ? ` (Plaid reference ${reference})` : ''}`));
        }
        else resolve(false);
      },
    });
    handler.open();
  });
}

/**
 * Open the connect window. `kind` is 'bank' or 'investments' for a new login;
 * `loginId` signs an existing one in again (Plaid's update mode), and with
 * `chooseAccounts` lets the person tick accounts it doesn't share yet or
 * untick ones it does (#24: Schwab's brokerage accounts, on the same login).
 * `onDone` runs after the server has what it needs. `onChoose` answers when the
 * server can't tell which bank it is (SameBank.jsx). Resolves to what the
 * server says of the connection, or true.
 */
export async function openLink({ kind = 'bank', loginId = null, chooseAccounts = false, onDone, onChoose } = {}) {
  const ask = loginId ? { login_id: loginId, ...(chooseAccounts ? { choose_accounts: true } : {}) } : { kind };
  const [{ link_token: token }, Plaid] = await Promise.all([
    money.post('/link/token', ask),
    loadPlaid(),
  ]);
  remember({ token, kind, loginId, chooseAccounts });
  return run(Plaid, { token, kind, loginId, onDone, onChoose });
}

/**
 * Finish a connection a bank's OAuth sign-in left for (Plaid: the same link
 * token, and `receivedRedirectUri` the whole address it came back to). A sign-in
 * again is marked reconnected, as each caller of openLink does; then `onDone`.
 * Resolves true when connected, false when the window was closed, and null when
 * the address is not a return; refuses when this device kept nothing to finish.
 */
export async function resumeLink({ href = globalThis.location?.href || '', onDone, onChoose } = {}) {
  if (!returningFromBank(new URL(href, 'http://x').search)) return null;
  const entry = remembered();
  if (!entry) {
    forget();
    throw new Error('The bank’s sign-in came back, but this device no longer has the connection it was for. Connect it again from Settings.');
  }
  const Plaid = await loadPlaid();
  return run(Plaid, {
    token: entry.token,
    kind: entry.kind || 'bank',
    loginId: entry.loginId || null,
    receivedRedirectUri: href,
    onChoose,
    onDone: async () => {
      if (entry.loginId) {
        await money.post(`/logins/${entry.loginId}/reconnected`, entry.chooseAccounts ? { choose_accounts: true } : {});
      }
      await onDone?.();
    },
  });
}
