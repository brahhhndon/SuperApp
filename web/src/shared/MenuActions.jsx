import { useEffect, useRef } from 'react';
import Icon from './Icon.jsx';
import { registerArrange, useShellArrangeHost } from './arrangeRegistry.js';

/**
 * A section's occasional actions, in the frame's Display menu under the
 * section's name (arrangeRegistry.js): things done now and then, which should
 * not hold screen over the page every day. Outside the frame (a test, a
 * specimen) they are a plain row of buttons, so they can still be reached.
 *
 * `actions`: `{ id, title, icon?, run }`. Each `run` is called through a ref,
 * so a new function every render does not register the entry again.
 */
export default function MenuActions({ group, actions }) {
  const hosted = useShellArrangeHost();
  const runs = useRef({});
  useEffect(() => {
    runs.current = Object.fromEntries(actions.map((a) => [a.id, a.run]));
  });
  const shape = JSON.stringify(actions.map((a) => [a.id, a.title, a.icon || '']));
  useEffect(() => {
    if (!hosted) return undefined;
    const offs = JSON.parse(shape).map(([id, title, icon]) => registerArrange({
      id: `${group}:${id}`, group, title, icon: icon || undefined, open: () => runs.current[id]?.(),
    }));
    return () => offs.forEach((off) => off());
  }, [hosted, group, shape]);
  if (hosted) return null;
  return (
    <div className="menu-actions" role="group" aria-label={group}>
      {actions.map((a) => (
        <button key={a.id} type="button" className="btn btn-ghost" onClick={a.run}>
          {a.icon && <Icon name={a.icon} />}{a.title}
        </button>
      ))}
    </div>
  );
}
