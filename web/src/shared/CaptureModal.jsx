import { Dialog } from '@base-ui/react/dialog';
import Capture from './Capture.jsx';
import Sheet from './Sheet.jsx';
import { useHandBack } from './opener.js';
import { atLeast, useMediaQuery } from './breakpoints.js';

/**
 * In-place Quick Capture: bottom Sheet on phone, crisp centered Dialog on
 * desktop. Keeps the user in context instead of navigating to `/search#add`.
 */
export default function CaptureModal({ open, onOpenChange }) {
  const phone = !useMediaQuery(atLeast('medium'));

  const handBack = useHandBack(open);

  const close = () => onOpenChange(false);

  if (phone) {
    return (
      <Sheet open={open} onClose={close} title="Add">
        <div className="cap-overlay-body">
          <Capture focusField hideHeading onNavigate={close} />
        </div>
      </Sheet>
    );
  }

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Backdrop className="palette-backdrop" />
        <Dialog.Popup className="cap-dialog" aria-label="Add something" ref={handBack} finalFocus={false}>
          <div className="cap-dialog-head">
            <h2 className="cap-dialog-title">Add</h2>
            <Dialog.Close className="palette-close" aria-label="Close">×</Dialog.Close>
          </div>
          <div className="cap-overlay-body">
            <Capture focusField hideHeading onNavigate={close} />
          </div>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
