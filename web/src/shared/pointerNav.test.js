import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { installLinkHold } from './pointerNav.js';

let uninstall;
let link;
let seen;
let went;
// Stands in for the router's Link, and keeps jsdom from navigating.
const router = (event) => { seen.push(event.detail); event.preventDefault(); };

/** A view transition whose DOM update finishes when `done()` is called. */
function startTransition() {
  let done;
  const updateCallbackDone = new Promise((resolve) => { done = resolve; });
  document.activeViewTransition = { updateCallbackDone };
  return async () => { done(); await updateCallbackDone; await Promise.resolve(); };
}

const click = (target, init = {}) => {
  const event = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ...init });
  target.dispatchEvent(event);
  return event;
};

beforeEach(() => {
  document.body.innerHTML = '<a id="city" href="/city"><span id="name">NYC</span></a>'
    + '<a id="away" href="https://example.com/">Away</a>';
  link = document.getElementById('city');
  seen = [];
  went = [];
  document.addEventListener('click', router);
  uninstall = installLinkHold(document, (to, pointer) => went.push([to, pointer]));
});

afterEach(() => {
  uninstall();
  document.removeEventListener('click', router);
  delete document.activeViewTransition;
});

describe('a link pressed as a transition starts', () => {
  it('passes straight through when no transition is running', () => {
    click(link, { detail: 1 });
    expect(seen).toEqual([1]);
  });

  it('is held until the transition has changed the DOM, then sent again as it was', async () => {
    const finish = startTransition();
    const first = click(document.getElementById('name'), { detail: 0 });
    expect(first.defaultPrevented).toBe(true);
    expect(seen).toEqual([]);
    await finish();
    expect(seen).toEqual([0]);
  });

  it('goes to the address of a link that went with the old page', async () => {
    const finish = startTransition();
    click(link, { detail: 1 });
    link.remove();
    await finish();
    expect(seen).toEqual([]);
    expect(went).toEqual([['/city', true]]);
  });

  it('passes through once that transition has updated', async () => {
    const finish = startTransition();
    click(link, { detail: 1 });
    await finish();
    click(link, { detail: 1 });
    expect(seen).toEqual([1, 1]);
  });

  it('leaves modified clicks, other buttons and other sites to the browser', () => {
    startTransition();
    click(link, { metaKey: true });
    click(link, { button: 1 });
    click(document.getElementById('away'));
    expect(seen).toEqual([0, 0, 0]);
  });

  it('installs once per document', () => {
    expect(installLinkHold(document, () => {})).toBeTypeOf('function');
    startTransition();
    click(link);
    expect(seen).toEqual([]);
  });
});
