import { useState } from 'react';
import {
  DndContext, KeyboardSensor, MouseSensor, TouchSensor, closestCenter, useSensor, useSensors,
} from '@dnd-kit/core';
import {
  SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import { restrictToParentElement, restrictToVerticalAxis } from '@dnd-kit/modifiers';
import { CSS } from '@dnd-kit/utilities';
import Icon from './Icon.jsx';
import { useMediaQuery } from './breakpoints.js';
import { haptic } from './haptic.js';
import './arrange.css';

/**
 * A list you put in your own order and choose what shows (arrange.js): Home's
 * tiles first, and any list a section wants to make arrangeable after.
 *
 * Two ways to move a row, one result (roadmap X1, 2026-11-07):
 *
 *   - Hold and drag. Each row has a grip at its leading edge. On a phone,
 *     hold it about half a second, then drag; with a mouse, just drag; with
 *     the keyboard, Space on the grip picks the row up, the arrow keys move
 *     it, Space drops it and Escape puts it back. Only the grip takes the
 *     gesture (`touch-action: none` there and nowhere else), so a finger
 *     anywhere else on the list still scrolls it, and the sheet's own swipe
 *     down leaves the grip alone (`data-base-ui-swipe-ignore`).
 *   - Move up and Move down on each row: the tap alternative CLAUDE.md rule 6
 *     asks of every drag, and on a phone the steadier of the two inside a
 *     sheet that itself drags.
 *
 * A drop is one save, however far the row went (`onPlace`), through the same
 * store as a Move, so what is hidden and "Back to the usual order" behave
 * exactly as before. Each row's switch shows or hides it; the last one shown
 * cannot be hidden, and says why.
 *
 * dnd-kit is only ever loaded with this list, which only ever loads with the
 * Arrange sheet (ArrangeButton.jsx loads that on the first press), so the
 * first download does not carry it.
 *
 * all:       [{ id, name, icon?, hidden }] in your order
 * onMove:    (id, -1 | 1); without it, no grips and no Move buttons: a list
 *            that is only shown or hidden (Today, whose order is the clock's)
 * onPlace:   (id, index) a drop: the row's new place in `all`
 * onHide:    (id, hide); without it, no switches: a list that is only put
 *            in order (Money's categories, whose hiding is their own)
 * onReset:   back to the app's order, showing what it shows at first;
 *            without it, no "Back to the usual order" and no count of shown
 * onDragging: (true | false) while a row is picked up (the sheet keeps
 *            Escape for the drag then, rather than closing)
 */

/* How long a finger holds the grip before the row lifts, and how far it may
   wander meanwhile: the research's 400–500 ms and 5–8 px (mobile_pwa_patterns). */
export const HOLD_MS = 450;
export const HOLD_TOLERANCE_PX = 6;

/** Where a drop puts the row: `over`'s place in the list, or null if it stayed put. */
export function dropIndex(all, activeId, overId) {
  if (overId === null || overId === undefined || activeId === overId) return null;
  const to = all.findIndex((item) => item.id === overId);
  return to < 0 || !all.some((item) => item.id === activeId) ? null : to;
}

const nameOf = (all, id) => all.find((item) => item.id === id)?.name || 'This row';
const placeOf = (all, id) => all.findIndex((item) => item.id === id) + 1;

/** What a screen reader hears while a row is carried, in the app's own words. */
export function announcementsFor(all) {
  return {
    onDragStart: ({ active }) => `Picked up ${nameOf(all, active.id)}. It is number ${placeOf(all, active.id)} of ${all.length}.`,
    onDragOver: ({ active, over }) => (over
      ? `${nameOf(all, active.id)} would go to number ${placeOf(all, over.id)} of ${all.length}.`
      : `${nameOf(all, active.id)} is outside the list.`),
    onDragEnd: ({ active, over }) => (over && over.id !== active.id
      ? `${nameOf(all, active.id)} moved to number ${placeOf(all, over.id)} of ${all.length}.`
      : `${nameOf(all, active.id)} stayed where it was.`),
    onDragCancel: ({ active }) => `${nameOf(all, active.id)} went back where it was.`,
  };
}

const INSTRUCTIONS = {
  draggable: 'Press Space to pick this row up. Then the up and down arrow keys move it, Space puts it down, '
    + 'and Escape puts it back. Move up and Move down do the same one step at a time.',
};

// The rows that make way for a carried one slide over --dur-base, the token
// for small moves, read from the page (dnd-kit wants milliseconds); nothing
// slides under reduced motion or when the keyboard moved it (CLAUDE.md rule 5).
function slide() {
  let ms = 0;
  try {
    ms = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--dur-base'));
  } catch {
    // No page to read (a test): the token's own value below.
  }
  return { duration: Number.isFinite(ms) && ms > 0 ? ms : 200, easing: 'var(--ease-out)' };
}

export default function ArrangeList({ label, all, onMove, onPlace, onHide, onReset, changed, onDragging }) {
  const shownCount = all.filter((item) => !item.hidden).length;
  const reduce = useMediaQuery('(prefers-reduced-motion: reduce)');
  const [carry, setCarry] = useState(null); // { id, keyboard }
  const [motion] = useState(slide);
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 4 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: HOLD_MS, tolerance: HOLD_TOLERANCE_PX } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates, scrollBehavior: 'auto' }),
  );
  const still = reduce || Boolean(carry?.keyboard);

  const lift = ({ active, activatorEvent }) => {
    setCarry({ id: active.id, keyboard: activatorEvent?.type === 'keydown' });
    onDragging?.(true);
    // On an iPhone the lift comes from dnd-kit's hold timer, outside the
    // touch itself, and iOS may not let a timer give a haptic: a phone
    // check. The drop below runs inside the finger's lift, where it can.
    haptic();
  };
  const settle = () => { setCarry(null); onDragging?.(false); };
  const drop = ({ active, over }) => {
    settle();
    const to = dropIndex(all, active.id, over?.id);
    if (to === null) return;
    onPlace?.(active.id, to);
    haptic();
  };

  if (!onMove) {
    return (
      <div className="arrange">
        <ol className="arrange-list" aria-label={label}>
          {all.map((item) => (
            <ShowRow key={item.id} item={item} last={!item.hidden && shownCount <= 1} onHide={onHide} />
          ))}
        </ol>
        <ArrangeFoot all={all} shownCount={shownCount} onReset={onReset} changed={changed} label="Show all" />
      </div>
    );
  }

  return (
    <div className="arrange">
      <DndContext sensors={sensors} collisionDetection={closestCenter}
        modifiers={[restrictToVerticalAxis, restrictToParentElement]}
        accessibility={{ announcements: announcementsFor(all), screenReaderInstructions: INSTRUCTIONS }}
        onDragStart={lift} onDragEnd={drop} onDragCancel={settle}>
        <SortableContext items={all.map((item) => item.id)} strategy={verticalListSortingStrategy}>
          <ol className={`arrange-list${carry ? ' is-sorting' : ''}`} aria-label={label}>
            {all.map((item, index) => (
              <ArrangeRow key={item.id} item={item} index={index} count={all.length} motion={still ? null : motion}
                last={!item.hidden && shownCount <= 1} onMove={onMove} onHide={onHide} />
            ))}
          </ol>
        </SortableContext>
      </DndContext>
      <ArrangeFoot all={all} shownCount={shownCount} onReset={onReset} changed={changed}
        label="Back to the usual order" />
    </div>
  );
}

function ArrangeFoot({ all, shownCount, onReset, changed, label }) {
  if (!onReset) return null;
  return (
    <>
      <p className="arrange-note" role="status">
        {shownCount === all.length ? `All ${all.length} shown` : `${shownCount} of ${all.length} shown`}
        {' · kept on this device'}
      </p>
      {/* Always there, dimmed until something changed: a button appearing
          after the first move grew the sheet, and on a phone every row slid
          up under the finger, so a second tap moved a different tile. */}
      <button type="button" className="btn arrange-reset" onClick={onReset} disabled={!changed}>
        {label}
      </button>
    </>
  );
}

function ShowSwitch({ item, last, onHide }) {
  if (!onHide) return null;
  return (
    <label className="arrange-show" title={last ? 'One has to stay' : undefined}>
      <input type="checkbox" role="switch" checked={!item.hidden} disabled={last}
        aria-label={`Show ${item.name}`} onChange={(e) => onHide(item.id, !e.target.checked)} />
      <span aria-hidden="true">{item.hidden ? 'Hidden' : 'Shown'}</span>
    </label>
  );
}

/** A row that is only shown or hidden. */
function ShowRow({ item, last, onHide }) {
  return (
    <li className={`arrange-row${item.hidden ? ' is-hidden' : ''}`}>
      {item.icon && <Icon name={item.icon} size={1.2} />}
      <span className="arrange-name">
        {item.name}
        {item.hidden && <span className="arrange-state"> · hidden</span>}
      </span>
      <ShowSwitch item={item} last={last} onHide={onHide} />
    </li>
  );
}

function ArrangeRow({ item, index, count, motion, last, onMove, onHide }) {
  const {
    attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging,
  } = useSortable({ id: item.id, transition: motion });
  const style = { transform: CSS.Translate.toString(transform), transition: motion ? transition : undefined };
  return (
    <li ref={setNodeRef} style={style}
      className={`arrange-row${item.hidden ? ' is-hidden' : ''}${isDragging ? ' is-carried' : ''}`}>
      <button type="button" ref={setActivatorNodeRef} className="arrange-grip" data-base-ui-swipe-ignore=""
        {...attributes} aria-roledescription="drag handle" aria-label={`Drag ${item.name} to reorder`}
        {...listeners}>
        <Icon name="grip" size={1.2} />
      </button>
      {item.icon && <Icon name={item.icon} size={1.2} />}
      <span className="arrange-name">
        {item.name}
        {item.hidden && <span className="arrange-state"> · hidden</span>}
      </span>
      <button type="button" className="arrange-move" aria-label={`Move ${item.name} up`}
        disabled={index === 0} onClick={() => onMove(item.id, -1)}>
        <Icon name="up" />
      </button>
      <button type="button" className="arrange-move" aria-label={`Move ${item.name} down`}
        disabled={index === count - 1} onClick={() => onMove(item.id, 1)}>
        <Icon name="down" />
      </button>
      <ShowSwitch item={item} last={last} onHide={onHide} />
    </li>
  );
}
