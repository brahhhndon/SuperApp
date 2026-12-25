import { useCallback, useEffect, useState } from 'react';
import { ApiError, money } from '../../shared/api.js';
import { isoDay, shortDate } from './lib.js';

/**
 * Face ID for private purchases: the browser half of apps/money/passkeys.py.
 *
 * A check is a passkey ceremony (navigator.credentials), with Face ID as the
 * user verification. It buys a few minutes, held here in memory only: never
 * in storage, so closing the app locks it again.
 *
 * Safari wants the passkey call to come from the tap itself, so the server's
 * options are fetched before the tap (`useFaceId`), and the tap goes straight
 * to Face ID. A tap whose options ran out fetches new ones and may need a
 * second tap; the message says so.
 */

export const HEADER = 'X-Money-Unlock';

let held = null; // { token, until }

export class FaceIdError extends Error {}

export function supported() {
  return typeof window !== 'undefined' && Boolean(window.isSecureContext)
    && typeof window.PublicKeyCredential === 'function' && Boolean(navigator.credentials);
}

/** Headers that carry a fresh unlock, or undefined when there is none. */
export function unlockHeaders() {
  return held && held.until > Date.now() ? { [HEADER]: held.token } : undefined;
}

export function forgetUnlock() {
  held = null;
}

/**
 * What a check opened closes with it: `relock` runs when the unlock runs out or the app leaves the
 * screen. The server stopped answering then, and the shop's name stayed drawn (review, Dec 24).
 * Nothing to do with Face ID off, when nothing was locked.
 */
export function useRelock(open, relock) {
  useEffect(() => {
    if (!open || !held) return undefined;
    const timer = setTimeout(relock, Math.max(0, held.until - Date.now()));
    const away = () => { if (document.visibilityState === 'hidden') relock(); };
    document.addEventListener('visibilitychange', away);
    away();                                   // gone already, before this could listen
    return () => {
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', away);
    };
  }, [open, relock]);
}

function remember(answer) {
  if (answer?.token) held = { token: answer.token, until: Date.now() + (answer.seconds || 0) * 1000 - 5000 };
}

// ── base64url, which is how WebAuthn's JSON carries bytes ────────────────────

// atob takes it unpadded: the HTML spec's "forgiving-base64 decode".
export function toBytes(text) {
  return Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
}

export function toText(buffer) {
  let binary = '';
  for (const byte of new Uint8Array(buffer)) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

const descriptors = (list) => (list || []).map((c) => ({ ...c, id: toBytes(c.id) }));

export function creationOptions(o) {
  return { ...o, challenge: toBytes(o.challenge), user: { ...o.user, id: toBytes(o.user.id) },
    excludeCredentials: descriptors(o.excludeCredentials) };
}

export function requestOptions(o) {
  return { ...o, challenge: toBytes(o.challenge), allowCredentials: descriptors(o.allowCredentials) };
}

function encodeCreated(cred) {
  const r = cred.response;
  return {
    id: cred.id, rawId: toText(cred.rawId), type: cred.type,
    response: { clientDataJSON: toText(r.clientDataJSON), attestationObject: toText(r.attestationObject),
      transports: typeof r.getTransports === 'function' ? r.getTransports() : [] },
    authenticatorAttachment: cred.authenticatorAttachment || null,
    clientExtensionResults: typeof cred.getClientExtensionResults === 'function' ? cred.getClientExtensionResults() : {},
  };
}

function encodeAsserted(cred) {
  const r = cred.response;
  return {
    id: cred.id, rawId: toText(cred.rawId), type: cred.type,
    response: { clientDataJSON: toText(r.clientDataJSON), authenticatorData: toText(r.authenticatorData),
      signature: toText(r.signature), userHandle: r.userHandle ? toText(r.userHandle) : null },
    authenticatorAttachment: cred.authenticatorAttachment || null,
    clientExtensionResults: typeof cred.getClientExtensionResults === 'function' ? cred.getClientExtensionResults() : {},
  };
}

// ── The ceremony ──────────────────────────────────────────────────────────────

export function prepare({ add = false } = {}) {
  return money.post('/face-id/begin', add ? { add: true } : {});
}

/**
 * Run what `prepare` set up. Call it from the tap, with nothing awaited
 * before it: the passkey call is its first step.
 */
export async function perform(ready) {
  if (!ready || ready.mode === 'off') return;
  if (ready.mode === 'elsewhere') {
    throw new FaceIdError(`Face ID for Money was set up at ${ready.hosts.join(' and ')}. Open the app there to use it.`);
  }
  if (ready.mode === 'unlock') {
    const cred = await navigator.credentials.get({ publicKey: requestOptions(ready.options) });
    remember(await money.post('/face-id/unlock', { credential: encodeAsserted(cred) }));
    return;
  }
  const cred = await navigator.credentials.create({ publicKey: creationOptions(ready.options) });
  remember(await money.post('/face-id/register', { credential: encodeCreated(cred) }, { headers: unlockHeaders() }));
}

/** "Mac (since Nov 3), iPhone (since Nov 4)": the devices that have Face ID for Money. */
export function devicesWords(devices) {
  return (devices || []).map((d) => {
    const day = d.created_at ? new Date(d.created_at) : null;
    const since = day && !Number.isNaN(day.getTime()) ? ` (since ${shortDate(isoDay(day))})` : '';
    return `${d.name || 'A device'}${since}`;
  }).join(', ');
}

/**
 * Said before the tap, wherever Face ID is asked (2026-11-09): when the
 * passkeys are on other devices iOS offers only "Scan QR code", and the
 * server can't know which device this is, so the screen says where they are.
 */
export function whereWords(ready) {
  // Set up at another address: no device can add this one from there, so only the tap's own answer helps.
  if (!ready?.devices?.length || ready.mode !== 'unlock') return '';
  return `Face ID for Money is set up on: ${devicesWords(ready.devices)}. On another device, add this one from a `
    + 'device that has it, or remove the old one there.';
}

/** A refusal that came with the devices it was asked of (useFaceId's check). */
class DevicesError extends Error {}

/** What went wrong, in words for the screen. */
export function faceIdMessage(err) {
  if (err instanceof DevicesError) return err.message;
  if (err instanceof FaceIdError) return err.message;
  if (err?.name === 'NotAllowedError') return 'Face ID didn’t finish. Tap again to try once more.';
  if (err?.name === 'InvalidStateError') return 'This device already has Face ID for Money.';
  if (err instanceof ApiError && err.status === 423) return 'Use Face ID first.';
  // The server words its refusals for the screen (passkeys.py), including a
  // password manager that answered without Face ID.
  if (err instanceof ApiError && err.status === 400) return err.message || 'That Face ID check didn’t go through. Tap again.';
  return err?.message || 'Face ID didn’t work.';
}

const FRESH_MS = 4 * 60 * 1000; // the server's challenge lasts five

/*
 * One set of options per kind of check (unlock, or add a device), shared by
 * every screen that may ask while it is open: Settings has three askers
 * (the switch, Add this device, Your changes), and each fetched its own, so
 * opening it sent POST /face-id/begin three times at once (2026-11-09).
 * A slot lives while anyone uses it; a check takes its options (each
 * challenge works once) and the slot fetches the next set for whoever is
 * still there.
 */
const slots = new Map();

function slotFor(add) {
  let slot = slots.get(add);
  if (!slot) {
    slot = { users: 0, ready: null, asking: false, round: 0, listeners: new Set() };
    slots.set(add, slot);
  }
  return slot;
}

function tell(slot) {
  for (const listen of slot.listeners) listen(slot.ready);
}

function fill(slot, add) {
  if (slot.asking || (slot.ready && Date.now() - slot.ready.at < FRESH_MS)) return;
  slot.asking = true;
  const round = slot.round;
  prepare({ add }).then((r) => {
    if (slot.round === round) slot.ready = r ? { ...r, at: Date.now() } : null;
  }).catch(() => {
    if (slot.round === round) slot.ready = null;
  }).finally(() => {
    if (slot.round !== round) return;
    slot.asking = false;
    tell(slot);
  });
}

/** The options for one check, taken: no one else may spend the same challenge. */
function take(slot) {
  const usable = slot.ready && Date.now() - slot.ready.at < FRESH_MS ? slot.ready : null;
  slot.ready = null;
  slot.round += 1;
  slot.asking = false;
  tell(slot);
  return usable;
}

/**
 * Options fetched ahead of the tap while `active`, and `check()` for the tap:
 * it resolves to the headers to send (undefined when Face ID is off).
 * `ready.devices` names the devices that have Face ID (whereWords).
 */
export function useFaceId(active, { add = false } = {}) {
  const [ready, setReady] = useState(null);
  const on = Boolean(active) && supported();

  useEffect(() => {
    if (!on) return undefined;
    const slot = slotFor(add);
    let live = true;
    const listen = (r) => { if (live) setReady(r); };
    slot.listeners.add(listen);
    slot.users += 1;
    // Another asker's options, already here: this one has them too.
    Promise.resolve().then(() => listen(slot.ready));
    fill(slot, add);
    return () => {
      live = false;
      slot.listeners.delete(listen);
      slot.users -= 1;
      if (slot.users <= 0 && slots.get(add) === slot) {
        slot.round += 1;
        slots.delete(add);
      }
    };
  }, [on, add]);

  const check = useCallback(async () => {
    if (!add) {
      const headers = unlockHeaders();
      if (headers) return headers;
    }
    if (!supported()) {
      throw new FaceIdError('Face ID works in Safari or the installed app, at the app’s https address.');
    }
    const slot = slots.get(add);
    const usable = slot ? take(slot) : null;
    try {
      // With nothing fetched yet, the fetch comes first and Safari may then
      // refuse the passkey call; the error asks for another tap, which has
      // fresh options by then.
      await perform(usable || await prepare({ add }));
    } catch (err) {
      // No passkey reached on this device looks like a cancel (iOS's "Scan
      // QR code" sheet, closed): say where Face ID is set up.
      const where = err?.name === 'NotAllowedError' ? whereWords(usable) : '';
      if (where) throw new DevicesError(`Face ID didn’t finish. ${where}`, { cause: err });
      throw err;
    } finally {
      const now = slots.get(add);
      if (now && now.users > 0) fill(now, add);
    }
    return unlockHeaders();
  }, [add]);

  return { ready: on ? ready : null, check };
}
