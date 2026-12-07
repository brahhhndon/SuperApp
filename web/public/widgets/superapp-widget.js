// SuperApp on the Home Screen: a widget for Scriptable (scriptable.app).
//
// iOS gives a web app no widgets of its own, so Scriptable draws this one
// from GET /api/widgets (server/widgets.py): what's up next, and a line each
// for Today, Date Night, Recipe Box, NYC and the trip. No Money, no Career,
// and a surprise night is "A surprise", because a Home Screen is seen by
// whoever is nearby.
//
// Set up (the Widgets page in the app says the same, with copy buttons):
//   1. In Scriptable, tap +, paste this script, and name it SuperApp.
//   2. Long-press the Home Screen, add a Scriptable widget (small, medium or
//      large), long-press it, Edit Widget: Script SuperApp, and Parameter the
//      server's address: the app's own address (https://…) to work anywhere,
//      or its tailnet address (http://100.x.y.z:8090) for Tailscale only.
//   3. Anywhere, not only on Tailscale: in Cloudflare Zero Trust, create a
//      service token and give the app's Access application a Service Auth
//      policy for it; put its Client ID in the server's
//      CF_ACCESS_SERVICE_TOKENS. Then run this script once in Scriptable and
//      paste the Client ID and Client Secret when it asks. They are kept in
//      Scriptable's Keychain, never in the script. The server lets that token
//      read the widget answer and nothing else (core/access.py).
//
// Tapping the widget opens the app at what it showed.
/* global args, config, Alert, Color, Font, Keychain, ListWidget, Request, Script */

const BASE = String(args.widgetParameter || '').trim().replace(/\/+$/, '');
// The service token, in Scriptable's Keychain (encrypted), set by running
// this script in the app: never in the script or the widget's Parameter.
const TOKEN_ID = 'superapp-access-client-id';
const TOKEN_SECRET = 'superapp-access-client-secret';
const INK = Color.dynamic(new Color('#1b1d21'), new Color('#eceef2'));
const DIM = Color.dynamic(new Color('#5d6470'), new Color('#9aa1ad'));
const GROUND = Color.dynamic(new Color('#f7f8fa'), new Color('#15171b'));
const NAMES = { today: 'Today', dining: 'Date Night', kitchen: 'Recipe Box', city: 'NYC', trip: 'Trip' };
const ORDER = { small: [], medium: ['dining', 'kitchen'], large: ['today', 'dining', 'kitchen', 'city', 'trip'] };

function token() {
  if (!Keychain.contains(TOKEN_ID) || !Keychain.contains(TOKEN_SECRET)) return null;
  return { 'CF-Access-Client-Id': Keychain.get(TOKEN_ID), 'CF-Access-Client-Secret': Keychain.get(TOKEN_SECRET) };
}

/** Run in the app: keep, replace or remove the service token. */
async function setUpToken() {
  const saved = Keychain.contains(TOKEN_ID);
  const alert = new Alert();
  alert.title = 'SuperApp widget, away from Tailscale';
  alert.message = saved
    ? 'A service token is saved. Paste a new one to replace it.'
    : 'Paste the Cloudflare Access service token’s Client ID and Client Secret, or skip to use Tailscale only.';
  alert.addTextField('Client ID (ends in .access)', '');
  alert.addSecureTextField('Client Secret', '');
  alert.addAction('Save');
  if (saved) alert.addDestructiveAction('Remove');
  alert.addCancelAction(saved ? 'Keep' : 'Skip');
  const chosen = await alert.present();
  if (chosen === 0) {
    const id = alert.textFieldValue(0).trim();
    const secret = alert.textFieldValue(1).trim();
    if (id && secret) {
      Keychain.set(TOKEN_ID, id);
      Keychain.set(TOKEN_SECRET, secret);
    }
  } else if (chosen === 1 && saved) {
    Keychain.remove(TOKEN_ID);
    Keychain.remove(TOKEN_SECRET);
  }
}

async function load() {
  const request = new Request(`${BASE}/api/widgets`);
  request.headers = { 'X-Requested-With': 'XMLHttpRequest', Accept: 'application/json', ...(token() || {}) };
  request.timeoutInterval = 20;
  const body = await request.loadJSON();
  const status = request.response && request.response.statusCode;
  if (status && status !== 200) throw new Error(status === 403 || status === 401
    ? (token() ? 'Not let in: is the service token still allowed?' : 'Not let in: is Tailscale on?')
    : `The server said ${status}`);
  return body;
}

function text(stack, value, { size = 13, bold = false, color = INK, lines = 1 } = {}) {
  const line = stack.addText(String(value || ''));
  line.font = bold ? Font.semiboldSystemFont(size) : Font.systemFont(size);
  line.textColor = color;
  line.lineLimit = lines;
  line.minimumScaleFactor = 0.8;
  return line;
}

function draw(data, family) {
  const widget = new ListWidget();
  widget.backgroundColor = GROUND;
  widget.setPadding(14, 14, 14, 14);
  // A widget is redrawn when iOS allows; ask for about every 15 minutes.
  widget.refreshAfterDate = new Date(Date.now() + 15 * 60 * 1000);

  const hero = data.hero || {};
  text(widget, hero.label || 'Up next', { size: 11, color: DIM });
  text(widget, hero.title || 'Nothing planned', { size: family === 'small' ? 15 : 17, bold: true, lines: 2 });
  const sub = [hero.time, hero.detail].filter(Boolean).join(' · ');
  if (sub) text(widget, sub, { size: 12, color: DIM, lines: family === 'small' ? 2 : 1 });
  widget.url = `${BASE}${hero.href || '/today'}`;

  const rows = (ORDER[family] || ORDER.medium).filter((id) => data.tiles && data.tiles[id]);
  if (rows.length) widget.addSpacer(8);
  for (const id of rows) {
    const tile = data.tiles[id];
    const row = widget.addStack();
    row.layoutHorizontally();
    row.url = `${BASE}${tile.href || ''}`;
    text(row, `${NAMES[id]}  `, { size: 12, bold: true, color: DIM });
    text(row, tile.line, { size: 12, color: tile.quiet ? DIM : INK });
    widget.addSpacer(3);
  }
  widget.addSpacer(null);
  return widget;
}

function problem(message) {
  const widget = new ListWidget();
  widget.backgroundColor = GROUND;
  text(widget, 'SuperApp', { size: 11, color: DIM });
  text(widget, message, { size: 13, lines: 4 });
  widget.refreshAfterDate = new Date(Date.now() + 5 * 60 * 1000);
  return widget;
}

const family = config.widgetFamily || 'medium';
if (!config.runsInWidget) await setUpToken();
let widget;
if (!BASE) {
  widget = problem('Edit this widget and set its Parameter to the server’s address.');
} else {
  try {
    widget = draw(await load(), family);
  } catch (error) {
    widget = problem(error && error.message ? error.message : 'Couldn’t reach the server.');
  }
}
if (config.runsInWidget) Script.setWidget(widget);
else await widget.presentMedium();
Script.complete();
