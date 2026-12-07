import { Menu } from '@base-ui/react/menu';

/**
 * RowMenu's menu, loaded on the first press (RowMenu.jsx): Base UI's, which
 * Home's tile menu already brings, so the two share a chunk. Focus goes back
 * to the row by RowMenu's hand (`finalFocus={false}`), before an item that
 * opens a sheet runs, so the sheet hands focus back to the row too.
 */
export default function RowMenuPopup({ anchor, label, items, onPick, onClose }) {
  return (
    <Menu.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
      <Menu.Portal>
        <Menu.Positioner className="row-menu-positioner" anchor={anchor} side="bottom" align="start"
          sideOffset={4} collisionPadding={8}>
          <Menu.Popup className="row-menu" aria-label={label} finalFocus={false}>
            {items.map((item) => (
              <Menu.Item key={item.label} className="row-menu-item" disabled={item.disabled}
                onClick={() => onPick(item)}>
                {item.label}
              </Menu.Item>
            ))}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}
