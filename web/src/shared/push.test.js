import { afterEach, describe, expect, it, vi } from 'vitest';
import { current, disable, enable, isIOS, isInstalled, sendTest, support, toKey } from './push.js';

const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1';

function world({ ios = false, installed = false, push = true, permission = 'default', subscription = null } = {}) {
  const pm = {
    getSubscription: vi.fn(async () => subscription),
    subscribe: vi.fn(async () => ({ endpoint: 'https://web.push.apple.com/x', toJSON: () => ({ endpoint: 'https://web.push.apple.com/x', keys: { p256dh: 'p', auth: 'a' } }) })),
  };
  const nav = {
    userAgent: ios ? IPHONE : 'Mozilla/5.0 (Macintosh)',
    standalone: ios ? installed : undefined,
    serviceWorker: { ready: Promise.resolve({ pushManager: pm }) },
  };
  const win = {
    matchMedia: () => ({ matches: installed }),
    Notification: push ? { permission, requestPermission: vi.fn(async () => 'granted') } : undefined,
  };
  if (push) win.PushManager = function PushManager() {};
  return { nav, win, pm };
}

afterEach(() => vi.restoreAllMocks());

describe('installed or in a tab', () => {
  const win = (match) => ({ matchMedia: (q) => ({ matches: q === match }) });
  it('counts iOS 27\'s fullscreen report, standalone, and navigator.standalone', () => {
    expect(isInstalled({}, win('(display-mode: fullscreen)'))).toBe(true);   // WebKit 264218
    expect(isInstalled({}, win('(display-mode: standalone)'))).toBe(true);
    expect(isInstalled({ standalone: true }, win(null))).toBe(true);
    expect(isInstalled({}, win('(display-mode: browser)'))).toBe(false);
    expect(isInstalled({}, {})).toBe(false);
  });
});

describe('whether this phone can', () => {
  it('an iPhone in Safari is told to install first; installed, it can', () => {
    const tab = world({ ios: true, push: false });
    expect(support(tab.nav, tab.win)).toMatchObject({ ok: false, reason: 'install' });
    expect(support(tab.nav, tab.win).how).toMatch(/Add to Home Screen/);
    const app = world({ ios: true, installed: true });
    expect(support(app.nav, app.win)).toEqual({ ok: true });
  });

  it('blocked is blocked, with where to fix it', () => {
    const w = world({ permission: 'denied' });
    expect(support(w.nav, w.win)).toMatchObject({ reason: 'denied' });
    // Where to allow them depends on where you are: the iPhone's Settings,
    // the Mac's System Settings for the Dock app, or a browser's own.
    expect(support(w.nav, w.win).how).toMatch(/browser’s site settings/);
    const dock = world({ permission: 'denied', installed: true });
    expect(support(dock.nav, dock.win).how).toMatch(/System Settings → Notifications/);
    const phone = world({ ios: true, installed: true, permission: 'denied' });
    expect(support(phone.nav, phone.win).how).toMatch(/^Notifications are blocked for this app\. Allow them in Settings →/);
  });

  it('a desktop browser without push is a browser problem, not an install one', () => {
    const w = world({ push: false });
    expect(support(w.nav, w.win).reason).toBe('browser');
    expect(isIOS({ userAgent: 'x', platform: 'MacIntel', maxTouchPoints: 5 })).toBe(true);
  });
});

describe('turning it on and off', () => {
  it('asks, subscribes with the server’s key, and tells the server which phone', async () => {
    const w = world({ ios: true, installed: true });
    const client = { get: vi.fn(async () => ({ public_key: 'BAEC' })), post: vi.fn(async () => ({})) };
    await enable({ nav: w.nav, win: w.win, client });
    expect(w.win.Notification.requestPermission).toHaveBeenCalled();
    const options = w.pm.subscribe.mock.calls[0][0];
    expect(options.userVisibleOnly).toBe(true);
    expect([...options.applicationServerKey]).toEqual([4, 1, 2]);
    expect(client.post).toHaveBeenCalledWith('/subscribe', { subscription: { endpoint: 'https://web.push.apple.com/x',
      keys: { p256dh: 'p', auth: 'a' } }, label: 'iPhone' });
  });

  it('a refusal is a sentence, and no subscription is made', async () => {
    const w = world();
    w.win.Notification.requestPermission = vi.fn(async () => 'denied');
    await expect(enable({ nav: w.nav, win: w.win, client: { get: vi.fn(), post: vi.fn() } })).rejects.toThrow(/not allowed/);
    expect(w.pm.subscribe).not.toHaveBeenCalled();
  });

  it('off tells the server first, then the browser; a test names this phone', async () => {
    const sub = { endpoint: 'https://web.push.apple.com/x', unsubscribe: vi.fn(async () => true) };
    const w = world({ subscription: sub });
    const client = { post: vi.fn(async () => ({ sent: 1 })) };
    expect(await current(w.nav)).toBe(sub);
    await disable({ nav: w.nav, client });
    expect(client.post).toHaveBeenCalledWith('/unsubscribe', { endpoint: sub.endpoint });
    expect(sub.unsubscribe).toHaveBeenCalled();
    await sendTest({ nav: w.nav, client });
    expect(client.post).toHaveBeenLastCalledWith('/test', { endpoint: sub.endpoint });
  });

  it('reads a base64url key into bytes', () => {
    expect([...toKey('BAEC')]).toEqual([4, 1, 2]);
    expect([...toKey('-_8')]).toEqual([251, 255]);
  });
});

describe('resync', async () => {
  const { resync } = await import('./push.js');
  const sub = { endpoint: 'https://push.example/1', toJSON: () => ({ endpoint: 'https://push.example/1', keys: {} }) };
  const nav = { serviceWorker: { ready: Promise.resolve({ pushManager: { getSubscription: async () => sub } }) }, userAgent: 'iPhone' };
  const store = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) }; };

  it('tells the server the subscription once a day, only where alerts are on', async () => {
    const real = globalThis.Notification;
    globalThis.Notification = { permission: 'granted' };
    try {
      const client = { post: vi.fn(async () => ({})) };
      const storage = store();
      expect(await resync({ nav, client, now: 1_000_000_000, storage })).toBe(true);
      expect(client.post).toHaveBeenCalledWith('/subscribe', expect.objectContaining({ subscription: expect.objectContaining({ endpoint: 'https://push.example/1' }) }));
      expect(await resync({ nav, client, now: 1_000_000_000 + 3600e3, storage })).toBe(false);
      expect(await resync({ nav, client, now: 1_000_000_000 + 25 * 3600e3, storage })).toBe(true);
      globalThis.Notification = { permission: 'default' };
      expect(await resync({ nav, client, now: 9e12, storage: store() })).toBe(false);
    } finally {
      globalThis.Notification = real;
    }
  });
});
