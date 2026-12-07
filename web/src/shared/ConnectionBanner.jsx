import { useEffect, useState } from 'react';
import { useConnection } from './store/status.js';
import { useNow } from './store/clock.js';

/**
 * The one line the shell shows when the app is not talking to its server
 * (phase 2.4; docs/ARCHITECTURE.md §3).
 *
 *   * Signed out: Cloudflare Access's session has ended. "Sign in again" is a
 *     top-level navigation, which is what reaches Access's sign-in page; an
 *     API call can only ever get the 401.
 *   * Offline: what is on screen came from this device's copy, and how old
 *     the oldest of it is.
 *   * The connection itself: a plain line when it drops ("You're offline.
 *     Changes will sync when you're back.") and a short one when it returns,
 *     each said once per change, never a modal (needs-you.md).
 *
 * `role="status"`: announced, not urgent. Nothing shows while all is well.
 */

export function agoLabel(at, now) {
  const minutes = Math.max(0, Math.floor((now - at) / 60000));
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? 'yesterday' : `${days} days ago`;
}

export function ConnectionBannerView({ signedOut = false, savedAt = null, now = savedAt, network = 'online', onSignIn }) {
  if (signedOut) {
    return (
      <div className="shell-banner" role="status">
        <span>Your sign-in has expired, so nothing new can load.</span>
        <button type="button" className="shell-banner-action" onClick={onSignIn}>Sign in again</button>
      </div>
    );
  }
  if (savedAt != null) {
    return (
      <div className="shell-banner" role="status">
        <span>No connection. Showing what this device saved, updated {agoLabel(savedAt, now)}.</span>
      </div>
    );
  }
  if (network === 'offline') {
    return <div className="shell-banner" role="status"><span>You’re offline. Changes will sync when you’re back.</span></div>;
  }
  if (network === 'back') {
    return <div className="shell-banner" role="status"><span>Back online.</span></div>;
  }
  return null;
}

function signIn() {
  // A navigation, not a fetch: Access answers navigations with its sign-in page.
  window.location.assign(window.location.href);
}

const BACK_MS = 4000;

/** 'online', 'offline', or 'back' for a few seconds after it returns. */
function useNetwork() {
  const [network, setNetwork] = useState(() => (globalThis.navigator?.onLine === false ? 'offline' : 'online'));
  useEffect(() => {
    let timer = null;
    const down = () => { clearTimeout(timer); setNetwork('offline'); };
    const up = () => {
      setNetwork('back');
      clearTimeout(timer);
      timer = setTimeout(() => setNetwork('online'), BACK_MS);
    };
    window.addEventListener('offline', down);
    window.addEventListener('online', up);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('offline', down);
      window.removeEventListener('online', up);
    };
  }, []);
  return network;
}

export default function ConnectionBanner() {
  const { signedOut, savedAt } = useConnection();
  const now = useNow({ every: 60000 });
  const network = useNetwork();
  return <ConnectionBannerView signedOut={signedOut} savedAt={savedAt} now={now} network={network} onSignIn={signIn} />;
}
