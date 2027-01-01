import { atLeast, useMediaQuery } from '../../../shared/breakpoints.js';
import { haptic } from '../../../shared/haptic.js';
import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ingredientsIn, namesAnAmount, scaleLine, splitSteps, timerName, timesIn } from '../utils.js';
import { useBusy } from '../../../shared/useBusy.js';
import { now as clockNow, useNow } from '../../../shared/store/clock.js';
import StarPicker from './StarPicker.jsx';
import { clearLocal } from '../../../shared/store/attention.js';
import { addMinute, dismissTimer, remaining, startTimer, useTimers } from '../../../shared/store/timers.js';
import { TimerChip } from '../../../shared/TimerChip.jsx';
import { useBackCloses } from '../../../shared/useBackCloses.js';
import { useFullScreenDialog } from '../../../shared/useFullScreenDialog.js';
import { register } from '../../../shared/shortcuts.js';
import { useSwipe } from '../../../shared/useSwipe.js';
import { viewerStorage } from '../../../shared/viewer.js';
// The section's own, here as well as in its index: Today opens this without the Recipe Box.
import '../styles.css';
import './cook-workbench.css';

/**
 * Cooking, with the phone propped against the backsplash
 * (docs/specs/recipe-box.md, "Cook mode, phone").
 *
 *   Gather    the cookware and ingredients to check off first, at the
 *             servings you are making (×½, ×1, ×2, ×3).
 *   Steps     one at a time in large type. Tap the left or right third of the
 *             step, swipe, use the buttons or the arrow keys to move. The
 *             ingredients a step uses show under it with their scaled amounts.
 *   Timers    a step that names a time offers a named timer ("Bake the
 *             bread"), one for each time it names (utils.js, timesIn, has
 *             the rules for fractions, "1 hr 10 min" and ranges). Timers live in the app's timer store, not here, so they
 *             keep running on the next step and on every other screen, and the
 *             server pushes when one ends with the phone locked. One that ends
 *             while this is open, or just before, fills the top of it until it
 *             is answered.
 *   Served    Serve asks how it was: stars and a note for the cook log. "Don't
 *             log it", Back and Escape leave without writing anything; after
 *             the last two (or Done cooking) Cook brings the stars and note back.
 *
 * The screen stays awake while this is open (Screen Wake Lock), and where you
 * were is kept on this phone for six hours, so a reload or a call picks up at
 * the same step. Only Save on the Served screen writes anything.
 */

const FACTORS = [0.5, 1, 2, 3];
const KEEP_MS = 6 * 60 * 60 * 1000;
const JUST_MS = 10 * 60 * 1000;                     // a timer that ended this long before opening is still news

/** Seconds of the first time a step names ("20 minutes", "1–2 hours" → the longer), or null. */
export function timerFor(step) {
  return timesIn(step)[0]?.seconds ?? null;
}

/** Every timer a step offers: [{ name, seconds }], in the order the step names them. */
export function timersFor(step, fallback) {
  return timesIn(step).map((time) => ({ name: timerName(step, fallback, time), seconds: time.seconds }));
}

export { clock } from '../../../shared/TimerChip.jsx';

function useWakeLock(active, nav = globalThis.navigator, doc = globalThis.document) {
  const lock = useRef(null);
  const [held, setHeld] = useState(false);
  useEffect(() => {
    if (!active || !nav?.wakeLock?.request) return undefined;
    let live = true;
    const take = async () => {
      try {
        lock.current = await nav.wakeLock.request('screen');
        if (live) setHeld(true);
        lock.current.addEventListener?.('release', () => { if (live) setHeld(false); });
      } catch {
        if (live) setHeld(false);
      }
    };
    const onVisible = () => { if (doc?.visibilityState === 'visible') take(); };
    take();
    doc?.addEventListener('visibilitychange', onVisible);
    return () => {
      live = false;
      doc?.removeEventListener('visibilitychange', onVisible);
      lock.current?.release?.();
      lock.current = null;
    };
  }, [active, nav, doc]);
  return held;
}

// ── Where you were, kept on this phone ──────────────────────────────────────

const placeKey = (recipe) => `superapp.cook.${recipe?.id || recipe?.title || ''}`;

export function readPlace(recipe, nowMs = Date.now()) {
  try {
    const kept = JSON.parse(viewerStorage()?.getItem(placeKey(recipe)) || 'null');
    return kept && nowMs - kept.at < KEEP_MS ? kept : null;
  } catch {
    return null;
  }
}

function keepPlace(recipe, place) {
  try {
    if (place) viewerStorage()?.setItem(placeKey(recipe), JSON.stringify({ ...place, at: Date.now() }));
    else viewerStorage()?.removeItem(placeKey(recipe));
  } catch { /* a convenience */ }
}

function Servings({ factor, onChange }) {
  return (
    <div className="cook-servings" role="group" aria-label="Servings">
      {FACTORS.map((f) => (
        <button key={f} type="button" className={`cook-factor${f === factor ? ' is-on' : ''}`}
          aria-pressed={f === factor} onClick={() => onChange(f)}>
          ×{f === 0.5 ? '½' : f}
        </button>
      ))}
    </div>
  );
}

function RunningTimers({ emptyHint, openedAt }) {
  const timers = useTimers();
  if (!timers.length) {
    return emptyHint ? <p className="cook-pane-empty">{emptyHint}</p> : null;
  }
  return <TimerList timers={timers} emptyHint={emptyHint} openedAt={openedAt} />;
}

/** Over, and while this was open or just before. One left from yesterday stays a chip. */
function justOver(timer, nowMs, openedAt) {
  if (!timer.done && remaining(timer, nowMs) > 0) return false;
  return (timer.endsAt ?? timer.doneAt ?? 0) >= openedAt - JUST_MS;
}

/** Each finished timer, across the top: from the stove, a chip that changed was too small to see. */
function FinishedTimers({ openedAt }) {
  const timers = useTimers();
  return timers.length ? <FinishedList timers={timers} openedAt={openedAt} /> : null;
}

function FinishedList({ timers, openedAt }) {
  const nowMs = useNow();
  const over = timers.filter((t) => justOver(t, nowMs, openedAt));
  // The button goes with its timer, so focus returns to the view, where the arrow keys work.
  const answer = (e, timer, act) => {
    // Not from someone typing the note: a tap on an iPhone leaves focus where it was.
    if (!e.currentTarget.closest('[role="dialog"]')?.querySelector('textarea:focus')) {
      e.currentTarget.closest('[role="dialog"]')?.focus({ preventScroll: true });
    }
    clearLocal(`timer-${timer.id}`);
    act(timer.id);
  };
  if (!over.length) return null;
  return (
    <div className="cook-finished-all">
      {over.map((t) => (
        <section key={t.id} className="cook-finished" role="alert">
          <p className="cook-finished-name">{t.name}</p>
          <p className="cook-finished-time">Time&rsquo;s up</p>
          <div className="cook-finished-actions">
            <button type="button" className="btn" aria-label={`+1 min for ${t.name}`} onClick={(e) => answer(e, t, addMinute)}>+1 min</button>
            <button type="button" className="btn" aria-label={`OK, ${t.name} is done`} onClick={(e) => answer(e, t, dismissTimer)}>OK</button>
          </div>
        </section>
      ))}
    </div>
  );
}

function IngredientChecklist({ lines, factor, got, onToggle, activeSet, itemClass = '' }) {
  return lines.map((line, n) => (/^\s*[a-z ]+:\s*$/i.test(line)
    ? <p key={`h-${n}`} className="cook-check-head">{line}</p>
    : (
      <label
        key={`i-${n}`}
        className={[itemClass, got.has(`i-${n}`) && 'is-got', activeSet?.has(line) && 'is-active-ing'].filter(Boolean).join(' ')}
      >
        <input type="checkbox" checked={got.has(`i-${n}`)} onChange={() => onToggle(`i-${n}`)} />
        <span>{scaleLine(line, factor)}</span>
      </label>
    )));
}

/** Mounted only while a timer exists, so the clock ticks only then. Those at the top are not here too. */
function TimerList({ timers, emptyHint, openedAt }) {
  const nowMs = useNow();
  const rest = timers.filter((t) => !justOver(t, nowMs, openedAt));
  if (!rest.length) return emptyHint ? <p className="cook-pane-empty">{emptyHint}</p> : null;
  return (
    <ul className="timer-list cook-timers" aria-label="Timers">
      {rest.map((t) => <TimerChip key={t.id} timer={t} nowMs={nowMs} />)}
    </ul>
  );
}

/** How it was. `onSave({ rating, notes })` is the cook log's; a failure is said here and the words stay. */
function Served({ draft, onDraft, onSave, onSkip }) {
  const [{ rating, notes }, setCook] = useState({ rating: 0, notes: '', ...draft });
  const [failed, setFailed] = useState('');
  const { run, props, busy } = useBusy();
  const title = useRef(null);
  // The Serve button went with the step, so focus comes here rather than to the page.
  useEffect(() => { title.current?.focus({ preventScroll: true }); }, []);
  const change = (part) => {
    const cook = { rating, notes, ...part };
    setCook(cook);
    onDraft(cook.rating || cook.notes.trim() ? cook : null);
  };
  const save = () => run('save', async () => {
    setFailed('');
    try {
      await onSave({ rating, notes: notes.trim() });
    } catch (err) {
      setFailed(`Not logged: ${err?.message || 'try again'}`);
    }
  });
  return (
    <section className="cook-served" aria-labelledby="cook-served-title">
      <h2 id="cook-served-title" className="cook-gather-title" ref={title} tabIndex={-1}>How was it?</h2>
      <StarPicker label="Rate this cook" value={rating} onChange={(n) => change({ rating: n })} />
      <label className="field">
        <span className="field-label">Note for next time</span>
        <textarea rows={3} value={notes} placeholder="Less salt, ten minutes more" onChange={(e) => change({ notes: e.target.value })} />
      </label>
      {failed && <p className="cooklog-error" role="alert">{failed}</p>}
      <div className="cook-served-actions">
        <button type="button" className="btn btn-ghost" disabled={Boolean(busy)} onClick={onSkip}>Don&rsquo;t log it</button>
        <button type="button" className="btn btn-primary" onClick={save} {...props('save')}>{busy ? 'Saving…' : 'Save to the cook log'}</button>
      </div>
    </section>
  );
}

/** `onServed({ rating, notes })` logs the cook; without it Serve only leaves. */
export default function CookMode({ recipe, onClose, onServed }) {
  const steps = splitSteps(recipe?.instructions);
  const lines = (recipe?.ingredients || '').split('\n').map((l) => l.trim()).filter(Boolean);
  const kit = [...(recipe?.equipment || []), ...(recipe?.tools || [])].filter(Boolean);
  const [openedAt] = useState(() => clockNow());
  const [kept] = useState(() => readPlace(recipe));
  const draft = onServed && kept?.draft;              // stars or a note typed and not saved
  const [stage, setStage] = useState(draft ? 'served' : kept ? 'cook' : 'gather');
  const [i, setI] = useState(() => Math.min(kept?.step ?? 0, Math.max(steps.length - 1, 0)));
  const [factor, setFactor] = useState(kept?.factor ?? 1);
  const [got, setGot] = useState(() => new Set());
  const [showIngredients, setShowIngredients] = useState(false);
  const held = useWakeLock(true);
  const desktop = useMediaQuery(atLeast('large'));
  // Cook mode fills the phone's screen; Back leaves it, not the Recipe Box.
  useBackCloses(steps.length > 0, onClose);
  // Focus on the view itself, not a button: Space goes to the next step.
  const box = useFullScreenDialog({ open: steps.length > 0, onClose });
  const step = steps[i] || '';
  const timers = timersFor(step, recipe?.title);
  const used = ingredientsIn(step, lines);
  const usedSet = new Set(used);
  // The step's own words are the recipe's, unscaled: "add 2 cups stock" read as the doubled
  // amount (review, Dec 24 2026). The ingredients under it are the scaled ones.
  const original = factor !== 1 && namesAnAmount(step)
    ? <p className="cook-original">Amounts in this step are for the original recipe.</p> : null;

  const count = steps.length;
  const isWorkbench = desktop && stage === 'cook';
  // A light tap you can feel on each step (haptic.js), from the tap or swipe
  // that moved it; the arrow keys of a keyboard need none, but it costs nothing.
  const go = useCallback((delta) => {
    haptic();
    setI((n) => Math.min(Math.max(n + delta, 0), count - 1));
  }, [count]);

  useEffect(() => {
    if (stage === 'cook') keepPlace(recipe, { step: i, factor, draft: kept?.draft });   // Today's has no Served to show it
  }, [recipe, stage, i, factor, kept]);

  const serve = () => {
    // Today's does not ask how it was: stars waiting to be logged stay for the recipe's own.
    keepPlace(recipe, !onServed && kept?.draft ? { step: i, factor, draft: kept.draft } : null);
    if (onServed) setStage('served'); else onClose();
  };

  useEffect(() => {
    if (stage !== 'cook') return undefined;
    const offs = [
      register({ id: 'cook-next-arrow', keys: 'arrowright', label: 'Next step', group: 'Cook mode', run: () => go(1) }),
      register({ id: 'cook-prev-arrow', keys: 'arrowleft', label: 'Previous step', group: 'Cook mode', run: () => go(-1) }),
      register({ id: 'cook-next-space', keys: 'space', label: 'Next step (Space)', group: 'Cook mode', run: () => go(1) }),
      register({ id: 'cook-prev-space', keys: 'shift+space', label: 'Previous step (Shift+Space)', group: 'Cook mode', run: () => go(-1) }),
    ];
    return () => offs.forEach((off) => off());
  }, [stage, go]);

  // A swipe across the step moves (the shared gesture, which leaves the
  // screen's edges to iOS's Back); a tap on its left or right third moves too.
  // The buttons below stay for anyone who cannot or would rather not do either.
  const swipe = useSwipe({ onLeft: () => go(1), onRight: () => go(-1), ignore: 'button, a, input, label' });
  const onTap = (e) => {
    if (e.target?.closest?.('button, a, input, label')) return;
    const box = e.currentTarget.getBoundingClientRect();
    if (!box.width) return;
    const at = (e.clientX - box.left) / box.width;
    if (at < 1 / 3) go(-1);
    else if (at > 2 / 3) go(1);
  };

  const toggle = (key) => setGot((s) => {
    const next = new Set(s);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });

  if (!steps.length) return null;

  const progressRow = (
    <div className="cook-progress-row">
      <p className="cook-count">
        Step {i + 1} of {count}
        {factor !== 1 && <span className="cook-scaled"> · ×{factor === 0.5 ? '½' : factor}</span>}
      </p>
      <div
        className="cook-progress"
        role="progressbar"
        aria-valuenow={i + 1}
        aria-valuemin={1}
        aria-valuemax={count}
        aria-label="Cooking progress"
      >
        <span
          className="cook-progress-fill"
          style={{ transform: `scaleX(${(i + 1) / Math.max(1, count)})` }}
        />
      </div>
    </div>
  );

  const timerButtons = timers.map(({ name, seconds }, n) => (
    <button key={n} type="button" className="btn cook-timer-start"
      onClick={() => startTimer({ name, seconds, url: '/kitchen' })}>
      Start timer · {timers.length > 1 ? `${name} · ` : ''}{formatShort(seconds)}
    </button>
  ));

  const nextAction = i < count - 1
    ? <button type="button" className="btn cook-next" onClick={() => go(1)}>Next ›</button>
    : <button type="button" className="btn cook-next" onClick={serve}>Serve</button>;

  // On the page itself, not inside the recipe's sheet: the sheet slides with
  // a transform, and a fixed layer inside one is held to the sheet's box.
  // Wrapped in the section's class, which its styles are scoped to, and its
  // `data-section`, which its colors are: over Today, <html> has neither.
  return createPortal(
    <div className="section-kitchen" data-section="kitchen">
      <div className={`cook${isWorkbench ? ' is-workbench' : ''}`} ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-label={`Cooking ${recipe.title}`}>
        <FinishedTimers openedAt={openedAt} />
        <div className="cook-head">
          <button type="button" className="btn btn-ghost" onClick={onClose}>Done cooking</button>
          <span className="cook-title">{recipe.title}</span>
          <span className="cook-awake" title={held ? 'The screen stays on while this is open' : 'This browser cannot keep the screen on'}>
            {held ? 'Screen on' : ''}
          </span>
        </div>

        {stage === 'served' ? (
          <Served draft={draft} onDraft={(cook) => keepPlace(recipe, cook && { step: i, factor, draft: cook })}
            onSave={async (cook) => { await onServed(cook); keepPlace(recipe, null); onClose(); }}
            onSkip={() => { keepPlace(recipe, null); onClose(); }} />
        ) : stage === 'gather' ? (
          <section className="cook-gather" aria-labelledby="cook-gather-title">
            <h2 id="cook-gather-title" className="cook-gather-title">Gather</h2>
            <Servings factor={factor} onChange={setFactor} />
            {kit.length > 0 && (
              <fieldset className="cook-check">
                <legend>Cookware</legend>
                {kit.map((item) => (
                  <label key={`k-${item}`} className={got.has(`k-${item}`) ? 'is-got' : ''}>
                    <input type="checkbox" checked={got.has(`k-${item}`)} onChange={() => toggle(`k-${item}`)} />
                    <span>{item}</span>
                  </label>
                ))}
              </fieldset>
            )}
            {lines.length > 0 && (
              <fieldset className="cook-check">
                <legend>Ingredients</legend>
                <IngredientChecklist lines={lines} factor={factor} got={got} onToggle={toggle} />
              </fieldset>
            )}
            <button type="button" className="btn cook-start" onClick={() => setStage('cook')}>Start cooking</button>
          </section>
        ) : desktop ? (
          <div className="cook-workbench">
            <aside className="cook-pane-ingredients" aria-label="Ingredients">
              <div className="cook-pane-head">
                <h2 className="cook-pane-title">Ingredients</h2>
                <Servings factor={factor} onChange={setFactor} />
              </div>
              {lines.length > 0 ? (
                <div className="cook-ing-list">
                  <IngredientChecklist
                    lines={lines}
                    factor={factor}
                    got={got}
                    onToggle={toggle}
                    activeSet={usedSet}
                    itemClass="cook-ing-item"
                  />
                </div>
              ) : (
                <p className="cook-pane-empty">No ingredients listed</p>
              )}
            </aside>

            <div className="cook-stage">
              {progressRow}
              {/* Taps and swipes anywhere here move; the buttons below are the
                  same moves for the keyboard and anyone who would rather. */}
              {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */}
              <div className="cook-body" onClick={onTap} {...swipe}>
                <p className="cook-step">{step}</p>
                {original}
                {used.length > 0 && (
                  <ul className="cook-uses" aria-label="Uses">
                    {used.map((line) => <li key={line}>{scaleLine(line, factor)}</li>)}
                  </ul>
                )}
              </div>
              <nav className="cook-nav" aria-label="Steps">
                <button type="button" className="btn btn-ghost cook-prev" onClick={() => go(-1)} disabled={i === 0}>‹ Back</button>
                {nextAction}
              </nav>
            </div>

            <aside className="cook-pane-timers" aria-label="Timers">
              <h2 className="cook-pane-title">Timers</h2>
              {timers.length > 0 && (
                <div className="cook-pane-timer-actions">{timerButtons}</div>
              )}
              <RunningTimers emptyHint="Timers you start from any step appear here" openedAt={openedAt} />
            </aside>
          </div>
        ) : (
          <>
            {progressRow}
            {/* Taps and swipes anywhere here move; the buttons below are the
                same moves for the keyboard and anyone who would rather. */}
            {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions */}
            <div className="cook-body" onClick={onTap} {...swipe}>
              <p className="cook-step">{step}</p>
                {original}
              {used.length > 0 && (
                <ul className="cook-uses" aria-label="Uses">
                  {used.map((line) => <li key={line}>{scaleLine(line, factor)}</li>)}
                </ul>
              )}
              {/* One button per time in the step; with two or more, each says
                  which ("Rest · 10 min", "Bake · 25 min"). */}
              {timerButtons}
              <RunningTimers openedAt={openedAt} />
            </div>
            <nav className="cook-nav" aria-label="Steps">
              <button type="button" className="btn btn-ghost cook-prev" onClick={() => go(-1)} disabled={i === 0}>‹ Back</button>
              <button type="button" className="btn btn-ghost" onClick={() => setShowIngredients((v) => !v)} aria-expanded={showIngredients}>
                Ingredients
              </button>
              {nextAction}
            </nav>
            {showIngredients && lines.length > 0 && (
              <section className="cook-ingredients" aria-label="Ingredients">
                <Servings factor={factor} onChange={setFactor} />
                <ul>{lines.map((line, n) => <li key={n}>{scaleLine(line, factor)}</li>)}</ul>
              </section>
            )}
          </>
        )}
      </div>
    </div>,
    document.body,

  );
}

/** "20 min", "1 hr 10 min", "45 sec": the length on the button that starts it. */
function formatShort(seconds) {
  if (seconds < 60) return `${seconds} sec`;
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  if (!h) return `${m} min`;
  return m ? `${h} hr ${m} min` : `${h} hr`;
}
