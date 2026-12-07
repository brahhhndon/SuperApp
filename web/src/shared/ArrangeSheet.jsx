import { useRef, useState } from 'react';
import Sheet from './Sheet.jsx';
import ArrangeList from './ArrangeList.jsx';
import { sameLayout, useSentLayout } from './arrange.js';

/**
 * Arrange, in the one sheet. Its own module so a screen loads it only when
 * Arrange is tapped: the sheet is Base UI's Drawer, which the screen the phone
 * opens on should not pay for.
 */
export default function ArrangeSheet({ open, onClose, title, label, arrangement, reorder = true }) {
  // While a row is picked up, Escape belongs to the drag: it puts the row
  // back. The sheet hears it first, so it declines to close and lets the key
  // on to dnd-kit, which listens on the document.
  const carrying = useRef(false);
  const close = (details) => {
    if (carrying.current) {
      details?.cancel?.();
      details?.allowPropagation?.();
      return;
    }
    onClose();
  };
  return (
    <Sheet open={open} onClose={close} title={title} titleId="arrange-sheet-title" closeLabel="Done">
      <ArrangeList label={label} all={arrangement.all} onMove={reorder ? arrangement.move : undefined} onPlace={reorder ? arrangement.place : undefined}
        onHide={arrangement.setHidden} onReset={arrangement.reset} changed={arrangement.changed}
        onDragging={(on) => { carrying.current = on; }} />
      <OtherDevices arrangement={arrangement} />
    </Sheet>
  );
}

const sentOn = (at) => {
  const when = new Date(at);
  return Number.isNaN(when.getTime()) ? '' : when.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
};

/**
 * Each device keeps its own order; this copies one to the others on request
 * (arrange.js useSentLayout). "Use it here" appears only when another device
 * sent an order this one does not already have.
 */
export function OtherDevices({ arrangement }) {
  const { sent, send } = useSentLayout(arrangement);
  const [note, setNote] = useState('');
  const offer = sent && !sameLayout(arrangement.all, sent);

  const sendIt = async () => {
    try {
      await send();
      setNote('Sent. On another device, open Arrange there and tap “Use it here”.');
    } catch (err) {
      setNote(err?.message || 'That didn’t send. Try again.');
    }
  };

  return (
    <div className="arrange-devices">
      {offer && (
        <div className="arrange-offer">
          <p>Your {sent.from}’s order{sent.at ? `, sent ${sentOn(sent.at)}` : ''}.</p>
          <button type="button" className="btn" onClick={() => {
            arrangement.adopt(sent.order, sent.hidden);
            setNote(`Using your ${sent.from}’s order.`);
          }}>
            Use it here
          </button>
        </div>
      )}
      <button type="button" className="btn" onClick={sendIt}>Send this order to my other devices</button>
      <p className="arrange-note" role="status">{note}</p>
    </div>
  );
}
