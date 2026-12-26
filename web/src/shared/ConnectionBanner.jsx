import { useEffect, useState } from 'react';
import { useConnection } from './store/status.js';
import { useNow } from './store/clock.js';
import { useUpdateReady } from './updateReload.js';

/**
 * The one line the shell shows when the app is not talking to its server
 * (phase 2.4; docs/ARCHITECTURE.md §3).
 *
 *   * Signed out: Cloudflare Access's session has ended. "Sign in again" is a
 *     top-level navigation, which is what reaches Access's sign-in page; an
 *     API call can only ever get the 401.
 *   * Offline: what is on screen came from this device's copy, and how old
 *     the oldest of it is.
 *   * Back, but part of the screen is still the old copy: it says so, with
 *     Refresh, until those parts have been read again.
 *   * The connection itself: a plain line when it drops ("You're offline.
 *     Changes won't save until you're back.") and a short one when it returns,
 *     each said once per change, never a modal (needs-you.md). It promised that
 *     changes would sync; nothing is queued, so they fail (review, Dec 24 2026).
 *   * A newer version of the app is on the server: "Update" loads it.
 *
 * `role="status"`: announced, not urgent. Nothing shows while all is well. The age
 * is outside it, or a screen reader would read the line again every minute.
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

export function ConnectionBannerView({ signedOut = false, savedAt = null, now = savedAt, network = 'online', reached = false, update = false,
  onSignIn, onRefresh }) {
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
      <div className="shell-banner">
        <span role="status">{reached ? 'Part of this screen is what this device saved.' : 'No connection. Showing what this device saved.'}</span>
        <span>Updated {agoLabel(savedAt, now)}.</span>
        {reached && <button type="button" className="shell-banner-action" onClick={onRefresh}>Refresh</button>}
      </div>
    );
  }
  if (network === 'offline') {
    return <div className="shell-banner" role="status"><span>You’re offline. Changes won’t save until you’re back.</span></div>;
  }
  if (network === 'back') {
    return <div className="shell-banner" role="status"><span>Back online.</span></div>;
  }
  if (update) {
    return (
      <div className="shell-banner" role="status">
        <span>A new version of the app is ready.</span>
        <button type="button" className="shell-banner-action" onClick={onRefresh}>Update</button>
      </div>
    );
  }
  return null;
}

function signIn() {
  // A navigation, not a fetch: Access answers navigations with its sign-in page.
  // `reload`, because assigning the address it already has does nothing at one with
  // a #hash, which most tabs have (review, Dec 24 2026).
  window.location.reload();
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
  const { signedOut, savedAt, reached } = useConnection();
  const update = useUpdateReady();
  const now = useNow({ every: 60000 });
  const network = useNetwork();
  return <ConnectionBannerView signedOut={signedOut} savedAt={savedAt} now={now} network={network} reached={reached} update={update}
    onSignIn={signIn} onRefresh={signIn} />;
}
