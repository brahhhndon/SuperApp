import { haptic } from '../../shared/haptic.js';
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router';
import SectionTabs, { useHashTab } from '../../shared/SectionTabs.jsx';
import { tabsOf } from '../../shared/sections.js';
import ArrangeButton from '../../shared/ArrangeButton.jsx';
import MenuActions from '../../shared/MenuActions.jsx';
import { useArrangement } from '../../shared/arrange.js';
import { sheetIsOpen } from '../../shared/useBackCloses.js';
import PullToRefresh from '../../shared/PullToRefresh.jsx';
import { useBackOnline } from '../../shared/store/status.js';
import CardGrid from './components/CardGrid.jsx';
import DetailSheet from './components/DetailSheet.jsx';
import RecipeForm from './components/RecipeForm.jsx';
import MakeSomethingTab from './components/MakeSomethingTab.jsx';
import WeekTab from './components/WeekTab.jsx';
import ListTab from './components/ListTab.jsx';
import { validateRecipe } from '@kitchen-lib/validate.js';
import { api } from './api.js';
import { loadFamilies } from './providers.js';
import { changedFields } from './edits.js';
import TrashSheet from './components/TrashSheet.jsx';
import { EMPTY_FILTERS } from './find.js';

// Base UI's Drawer loads the first time a recipe, the form or the audit opens:
// imported here it was part of the Recipe Box's first download, ahead of the
// recipes themselves (Oct 29), as Trip's place sheet already avoids.
const Sheet = lazy(() => import('../../shared/Sheet.jsx'));

const KITCHEN_TABS = tabsOf('kitchen').map((t) => t.id);
// The tabs in your order, any you don't use hidden, kept on this device
// (arrange.js). A hidden tab still opens from a link to it.
const TAB_ITEMS = tabsOf('kitchen').map((t) => ({ id: t.id, name: t.label }));
const initialFilters = EMPTY_FILTERS;

function dropFromAddress(name) {
  const { pathname, search, hash } = globalThis.location;
  const asked = new URLSearchParams(search);
  if (!asked.has(name)) return;
  asked.delete(name);
  const rest = asked.toString();
  globalThis.history.replaceState(globalThis.history.state, '', `${pathname}${rest ? `?${rest}` : ''}${hash}`);
}

export default function App() {
  const [recipes, setRecipes] = useState(null);

  // The masthead renders before the first load resolves, so these count over
  // an empty list rather than guarding at the call site.
  const counts = useMemo(() => {
    const all = recipes || [];
    const by = (status) => all.filter((r) => r.status === status).length;
    return { week: by('Make this week'), rotation: by('In rotation'), toTry: by('Want to try') };
  }, [recipes]);
  const [pantry, setPantry] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const tabs = useArrangement('kitchen:tabs', TAB_ITEMS);
  const [tab, chooseTab] = useHashTab(KITCHEN_TABS, { storageKey: 'kitchen.tab', fallback: tabs.shown[0].id });
  const [filters, setFilters] = useState(initialFilters);
  // The week "Open the list" came from, for the List to be built for. A tab tapped forgets
  // it: the List only looked at builds nothing.
  const [listWeek, setListWeek] = useState(null);
  const [sheet, setSheet] = useState(null); // {kind:'detail'|'form'|'audit', id?, cook?}
  // Mounted from the first opening on, so that closing still animates.
  const [sheetUsed, setSheetUsed] = useState(false);
  if (sheet && !sheetUsed) setSheetUsed(true);
  const [toastMsg, setToastMsg] = useState('');
  const [toastAction, setToastAction] = useState(null); // { label, run } — an Undo
  const [cooking, setCooking] = useState(false);   // Cook mode is open over the recipe
  const [formUnsaved, setFormUnsaved] = useState(false);
  const toastTimer = useRef(null);
  const [plannedHere, setPlannedHere] = useState(0);     // meals planned from a recipe, so This week reads again

  const load = () => Promise.all([api.listRecipes(), api.getPantry()])
    .then(([r, p]) => { setRecipes(r); setPantry(p); setLoadError(null); })
    .catch((err) => setLoadError(err?.message || String(err)));
  useEffect(() => { load(); loadFamilies(); }, []);
  useBackOnline(() => { load(); loadFamilies(); });

  // Stable, because the week reads again whenever it changes: a new toast
  // each render meant one failed read showed a toast, the toast re-rendered,
  // and the week read again, without end (Oct 29: 77 requests in a minute).
  // With an action (an Undo), it stays long enough to reach, and is tappable.
  const toast = useCallback((msg, action = null) => {
    setToastMsg(msg);
    setToastAction(action);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => { setToastMsg(''); setToastAction(null); }, action ? 8000 : 2200);
  }, []);

  // An Undo that failed changed nothing, so it is offered again with why. It was thrown
  // away: the message left as you tapped, whatever became of it (review, Dec 24 2026).
  const runToastAction = async (action) => {
    clearTimeout(toastTimer.current);
    setToastMsg('');
    setToastAction(null);
    try {
      await action.run();
    } catch (err) {
      toast(`${action.label === 'Undo' ? 'Could not undo that' : 'That did not work'}: ${err?.message || 'try again'}`, action);
    }
  };

  // The recipe, the form and the audit open in the shared Sheet (CLAUDE.md
  // rule 1), which closes on Back, the iOS edge swipe, Escape, a drag down
  // and its Close, and hands focus back. Recipe Box had its own overlay until
  // Oct 29, and only it ran up under the status bar.
  const closeSheet = () => { setSheet(null); setCooking(false); };

  // Closed by Escape, a tap outside, its × or Back with something typed in the form: asked first.
  // The form's own Cancel and Save say what they do.
  const requestClose = (details, back) => {
    if (sheet?.kind === 'form' && formUnsaved
      && !window.confirm('Close without saving? What you typed will be lost.')) {
      details?.cancel?.();
      back?.cancel?.();
      return;
    }
    closeSheet();
  };

  // Over whichever tab it was opened from, so closing it is back where you were
  // (it moved to Box until Dec 25, which lost your place in This week).
  const openDetail = (id) => setSheet({ kind: 'detail', id });

  // The tab and the open recipe live in the address (CLAUDE.md rule 7), so a
  // link from Needs-you lands: /kitchen#week, /kitchen?open=<id>, and with
  // &cook=1 (Today's Start cooking) straight in cook mode. Each link is
  // followed once — the key changes on every navigation — so closing the sheet
  // does not reopen it when the list reloads. `cook` leaves the address as the
  // link is followed, or a reload after cooking opened cook mode again (review,
  // Dec 28 2026); `open` stays for a reload and leaves when the sheet closes.
  // Both on the page's own entry, not through the router: the key stays.
  const location = useLocation();
  const followed = useRef('');
  const shown = useRef('');       // the link whose sheet has been open
  useEffect(() => {
    if (sheet) { shown.current = followed.current; return undefined; }
    if (shown.current !== location.key) return undefined;
    // Still on the sheet's entry, it is about to be taken out: wait for that.
    // One left by a reload has nobody to take it out. The router says nothing
    // of either, the address being the same, so popstate does.
    const settle = () => {
      const { history, location: { search } } = globalThis;
      if ((history.state?.key ?? 'default') !== location.key || !new URLSearchParams(search).has('open')) return;
      if (!history.state?.sheet) dropFromAddress('open');
      else if (!sheetIsOpen(history.state)) history.back();
    };
    settle();
    globalThis.addEventListener('popstate', settle);
    return () => globalThis.removeEventListener('popstate', settle);
  }, [location, sheet]);
  useEffect(() => {
    const asked = new URLSearchParams(location.search);
    const open = asked.get('open');
    if (!open || !recipes || followed.current === location.key) return;
    followed.current = location.key;
    if (recipes.some((r) => r.id === open)) {
      chooseTab('box');
      // Before the sheet opens: its own entry copies the address.
      dropFromAddress('cook');
      setSheet({ kind: 'detail', id: open, cook: asked.get('cook') === '1' });
    }
  }, [location, recipes, chooseTab]);
  // The form keeps the recipe as it opened it (`base`): a save sends only what
  // changed from that, with those fields' values then as `was`.
  const openForm = (id) => setSheet({ kind: 'form', id: id || null, base: id ? recipes.find((x) => x.id === id) : null });
  const openAdd = () => openForm(null);

  // Every change here is laid over the list as it is now (`setRecipes((all) =>
  // ...)`), never over `recipes` as it was when a long call began: an audit
  // is many seconds, and a heart tapped meanwhile was undone (review, Nov 15).
  // A proposed fix lives only on screen, so a PATCH answer (which has none)
  // keeps the one waiting, unless the fix is what was just applied.
  const replaceRecipe = (fresh, { keepFix = true } = {}) => setRecipes((all) => all.map((x) => {
    if (x.id !== fresh.id) return x;
    if (!keepFix || fresh.pendingFix || !x.pendingFix) return fresh;
    return { ...fresh, pendingFix: x.pendingFix, pendingFixNote: x.pendingFixNote, pendingFixRequest: x.pendingFixRequest };
  }));

  // One field, PATCHed (Nov 14): a heart, a star or a status used to PUT the
  // whole recipe as this page loaded it, which put back anything Notion or the
  // other phone had changed since. The answer is the recipe as it is now.
  const patchOne = async (id, changes, done, failed) => {
    const r = recipes.find((x) => x.id === id);
    if (!r) return;
    setRecipes((all) => all.map((x) => (x.id === id ? { ...x, ...changes } : x)));
    try {
      replaceRecipe(await api.patchRecipe(id, changes));
      if (done) toast(done);
    } catch {
      replaceRecipe(r);
      toast(failed);
    }
  };

  const toggleFav = (id) => {
    const r = recipes.find((x) => x.id === id);
    if (!r) return;
    haptic();
    patchOne(id, { fav: !r.fav }, r.fav ? 'Removed from favorites' : 'Added to favorites', 'Could not save that change');
  };

  const setRating = (id, n) => patchOne(id, { rating: n }, null, 'Could not save the rating');

  const setStatus = (id, status) => patchOne(id, { status }, `Marked ${status}`, 'Could not save the status');

  const auditRecipe = async (id, provider) => {
    try {
      const updated = await api.auditRecipe(id, provider);
      setRecipes((all) => all.map((x) => (x.id === id ? updated : x)));
      const latest = updated.audits?.[0]; // most recent — the check that just ran
      toast(latest?.ok ? 'Audit passed — no concerns' : updated.pendingFix ? 'Audit flagged a concern — a fix is available' : 'Audit flagged a possible concern');
    } catch (err) {
      toast(`Could not audit that recipe: ${err.message}`);
    }
  };

  // A cook-requested tweak, not a correctness check — "make this better" rather than
  // "find what's wrong." Shares the same pendingFix/pendingFixNote response shape (and
  // the same review-before-applying UI) as an audit's proposed fix.
  const suggestImprovement = async (id, request) => {
    try {
      const updated = await api.improveRecipe(id, request);
      setRecipes((all) => all.map((x) => (x.id === id ? updated : x)));
      toast('Improvement ready — review before applying');
    } catch (err) {
      toast(`Could not get a suggestion: ${err.message}`);
    }
  };

  const fetchPhoto = async (id) => {
    try {
      const res = await api.fetchRecipePhoto(id);
      const updated = res?.recipe || (res?.id ? res : null);
      if (updated) {
        replaceRecipe(updated);
      } else if (res?.imageUrl) {
        setRecipes((all) => all.map((x) => (x.id === id ? { ...x, imageUrl: res.imageUrl } : x)));
      }
      const hasPhoto = Boolean(updated?.imageUrl || res?.imageUrl);
      toast(hasPhoto ? 'Photo added' : 'No photo found on that page');
    } catch (err) {
      toast(`Could not fetch photo: ${err.message}`);
    }
  };

  const removePhoto = async (recipe) => {
    if (!recipe?.id || !recipe.imageUrl) return;
    const prev = recipe.imageUrl;
    try {
      replaceRecipe(await api.patchRecipe(recipe.id, { imageUrl: '' }, { imageUrl: prev }));
      toast('Photo removed', {
        label: 'Undo',
        run: async () => {
          replaceRecipe(await api.patchRecipe(recipe.id, { imageUrl: prev }, { imageUrl: '' }));
        },
      });
    } catch (err) {
      if (err.status === 409 && err.body?.recipe) {
        replaceRecipe(err.body.recipe);
        toast('This recipe changed elsewhere. Reloaded it.');
      } else {
        toast(`Could not remove photo: ${err.message}`);
      }
    }
  };

  // Applies a pendingFix (from either an audit or an improvement request) — never
  // automatic, only ever triggered by the user clicking "Apply fix" after reviewing it.
  // Reuses the normal recipe update path (same as any manual edit). When the fix came
  // from an improvement request (pendingFixRequest is set), also logs what changed and
  // why into "Our swaps" — so a recipe that gets better between two cooks has a record
  // of what actually changed, not just the end result. The note carries no rating:
  // "Our swaps" is shared (and goes to Notion), while ratings are each person's own,
  // so whoever pressed Apply would be writing their stars into the other's recipe.
  const applyRecipeFix = async (id) => {
    const r = recipes.find((x) => x.id === id);
    if (!r || !r.pendingFix) return;
    const swapNote = r.pendingFixRequest
      ? `${new Date().toLocaleDateString()}: ${r.pendingFixRequest}`
      : null;
    const changes = {
      ingredients: r.pendingFix.ingredients,
      instructions: r.pendingFix.instructions,
      ...(swapNote ? { swaps: [r.swaps, swapNote].filter(Boolean).join('\n') } : {}),
    };
    // `was`: the fix was written against these; changed since, it is not applied.
    const was = { ingredients: r.ingredients, instructions: r.instructions, ...(swapNote ? { swaps: r.swaps } : {}) };
    try {
      replaceRecipe(await api.patchRecipe(id, changes, was), { keepFix: false });
      toast('Fix applied');
    } catch (err) {
      if (err.status === 409 && err.body?.recipe) {
        replaceRecipe(err.body.recipe, { keepFix: false });
        toast('This recipe changed since the fix was written, so it was not applied. Reloaded it.');
      } else {
        toast(`Could not apply the fix: ${err.message}`);
      }
    }
  };

  const saveRecipe = async (data) => {
    try {
      if (data.id) {
        const base = sheet?.base || recipes.find((x) => x.id === data.id);
        const { changes, was, any } = changedFields(base, data);
        if (any) replaceRecipe(await api.patchRecipe(data.id, changes, was));
        toast(any ? 'Saved' : 'Nothing changed');
      } else {
        const created = await api.createRecipe(data);
        setRecipes((all) => [created, ...all]);
        toast('Added to the box');
      }
      closeSheet();
    } catch (err) {
      if (err.status === 409 && err.body?.recipe) {
        // Changed underneath (Notion, the other phone): the form opens again on
        // the recipe as it is now, with this edit's own changes laid over it.
        const fresh = err.body.recipe;
        const { changes } = changedFields(sheet?.base, data);
        replaceRecipe(fresh);
        setSheet({ kind: 'form', id: fresh.id, base: fresh, draft: { ...fresh, ...changes }, round: (sheet?.round || 0) + 1 });
        toast(`Changed elsewhere since you opened it (${(err.body.fields || []).join(', ')}). Check your edit and save again.`);
        return;
      }
      toast(`Could not save: ${err.message}`);
    }
  };

  const bringBack = async (id) => {
    const back = await api.restoreRecipe(id);
    setRecipes((all) => [back, ...all.filter((x) => x.id !== id)]);
    toast(`Restored "${back.title}"`);
    return back;
  };
  const restoreRecipe = async (id) => {
    try {
      return await bringBack(id);
    } catch (err) {
      toast(`Could not restore it: ${err.message}`);
      return null;
    }
  };

  // Reversible (Nov 14): to the trash for 30 days, with Undo here and Restore in
  // Recently deleted. No "cannot be undone" confirm, because it can.
  const deleteRecipe = async (id) => {
    const r = recipes.find((x) => x.id === id);
    if (!r) return;
    try {
      await api.deleteRecipe(id);
      setRecipes((all) => all.filter((x) => x.id !== id));
      closeSheet();
      toast(`Deleted "${r.title}"`, { label: 'Undo', run: () => bringBack(id) });
    } catch (err) {
      toast(err.status === 403 ? err.message : 'Could not delete that recipe');
    }
  };

  const saveGenerated = async (g, status = 'Want to try') => {
    try {
      const created = await api.createRecipe({
        title: g.title, cat: g.cat || 'Dinner', status,
        cuisine: g.cuisine || 'Other', protein: g.protein || 'n/a',
        prepTime: g.prepTime || 0, cookTime: g.cookTime || 0, passiveTime: g.passiveTime || 0,
        passiveWhy: g.passiveTime ? 'Chilling or resting time' : '',
        servings: g.servings || 4, difficulty: g.difficulty || 'Easy',
        equipment: g.equipment || [], tools: g.tools || [],
        ingredients: g.ingredients || '', instructions: g.instructions || '',
        notes: [g.why, g.uses && `Clears: ${g.uses}`, g.keeps && `Keeps: ${g.keeps}`, g.pairs && `Use on: ${g.pairs}`].filter(Boolean).join('\n'),
        steps: [],
      });
      setRecipes((all) => [created, ...all]);
      toast('Saved to your Recipe Box');
    } catch (err) {
      toast(`Could not save: ${err.message}`);
    }
  };

  const surpriseMe = () => {
    if (!recipes.length) return;
    const pick = recipes[Math.floor(Math.random() * recipes.length)];
    openDetail(pick.id);
  };

  const exportRecipes = () => {
    if (!recipes) return;
    const blob = new Blob([JSON.stringify(recipes, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'recipe-box-export.json';
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  const openAudit = () => setSheet({ kind: 'audit' });

  // Only when there is nothing to show: a refresh that failed used to take the whole box,
  // and the recipe you were cooking from, off the screen (review, Dec 24 2026).
  if (loadError && (!recipes || !pantry)) {
    return (
      <div className="wrap">
        <p role="alert" style={{ color: 'var(--k-critical)', marginTop: 40 }}>Could not load the recipe box: {loadError}</p>
        <button type="button" className="btn" onClick={load}>Try again</button>
      </div>
    );
  }
  if (!recipes || !pantry) {
    return <div className="wrap"><p className="loading">Loading…</p></div>;
  }

  const auditRows = sheet?.kind === 'audit'
    ? recipes.map((r) => ({ r, issues: validateRecipe(r).filter((i) => i.sev !== 'ok') })).filter((x) => x.issues.length)
    : [];

  /**
   * Recipes no model has ever reviewed.
   *
   * Two different things are called an audit here. `validateRecipe` is the
   * structural pass above — missing times, crammed headers — and runs locally
   * on every recipe every time. `recipe_audits` is the per-provider review, and
   * it only ever ran on a recipe you already suspected, because nothing said
   * which ones had never been looked at. The data was in the list all along.
   *
   * Oldest first: a recipe added two years ago and never checked is a better
   * use of a click than last night's.
   */
  const neverAudited = sheet?.kind === 'audit'
    ? recipes.filter((r) => !(r.audits || []).length)
        .sort((a, b) => (a.added || 0) - (b.added || 0))
    : [];

  return (
    <div className="wrap">
      {/* Not while a recipe is open: a pull inside the sheet scrolls it. */}
      <PullToRefresh onRefresh={load} enabled={!sheet} />
      <header className="masthead">
        <h1>Recipe Box</h1>
        <div className="tabrow">
          <SectionTabs label="Recipe Box" current={tab} onChoose={(id) => { setListWeek(null); chooseTab(id); }}
            tabs={tabs.all.filter((t) => !t.hidden || t.id === tab).map((t) => ({ id: t.id, label: t.name }))} />
          {/* Four numbers that had a row of their own under the masthead, for
              four short facts, on a screen you open to scan a grid. The tab row
              was already half empty to the right of three tabs. */}
          <div className="counts">
            <span><b>{recipes.length}</b> saved</span>
            <span><b>{counts.week}</b> this week</span>
            <span><b>{counts.rotation}</b> in rotation</span>
            <span><b>{counts.toTry}</b> to try</span>
          </div>
        </div>
      </header>

      {loadError && (
        <p className="week-strip-error" role="alert">
          Could not refresh, so this is how it was: {loadError}{' '}
          <button type="button" className="btn" onClick={load}>Try again</button>
        </p>
      )}

      {tab === 'week' ? (
        <WeekTab changes={plannedHere} recipes={recipes} pantry={pantry} onOpenRecipe={openDetail} toast={toast}
          onOpenList={(offset) => { setListWeek(offset); chooseTab('list'); }} />
      ) : tab === 'list' ? (
        <ListTab toast={toast} weekOffset={listWeek} />
      ) : tab === 'box' ? (
        <CardGrid recipes={recipes} filters={filters} setFilters={setFilters} onOpen={openDetail} onToggleFav={toggleFav} onAdd={openAdd} onPickOne={surpriseMe} pantry={pantry} />
      ) : (
        <MakeSomethingTab recipes={recipes} pantry={pantry} setPantry={setPantry} onOpenRecipe={openDetail} onSaveGenerated={saveGenerated} toast={toast} />
      )}

      <ArrangeButton arrangement={tabs} title="Arrange Recipe Box" label="Recipe Box's tabs" />

      {/* Done now and then, so in the Display menu under Recipe Box rather than a
          bar fixed over the recipes (Nov 24). Pick one is beside + Add (CardGrid). */}
      <MenuActions group="Recipe Box" actions={[
        { id: 'audit', title: 'Audit all', run: openAudit },
        { id: 'trash', title: 'Recently deleted', run: () => setSheet({ kind: 'trash' }) },
        { id: 'export', title: 'Export', icon: 'download', run: exportRecipes },
      ]} />

      {(() => {
        const title = sheet?.kind === 'detail' ? recipes?.find((x) => x.id === sheet.id)?.title
          : sheet?.kind === 'form' ? (sheet.id ? 'Edit recipe' : 'Add a recipe')
            : sheet?.kind === 'audit' ? 'Full audit'
              : sheet?.kind === 'trash' ? 'Recently deleted' : '';
        return sheetUsed && (
          <Suspense fallback={null}>
            <Sheet open={Boolean(sheet)} onClose={requestClose} dismissible={!cooking} title={title} titleId="kitchen-sheet-title"
              scope="section-kitchen" className="k-sheet" closeLabel={sheet?.kind === 'detail' ? 'Close recipe' : 'Close'}>
            {sheet?.kind === 'detail' && (() => {
              const r = recipes.find((x) => x.id === sheet.id);
              return r ? (
                <DetailSheet key={`${r.id}:${sheet.cook ? 'cook' : ''}`} recipe={r} startCooking={sheet.cook} onClose={closeSheet} onEdit={openForm} onDelete={deleteRecipe} onToggleFav={toggleFav} onSetRating={setRating} onSetStatus={setStatus} onAuditRecipe={auditRecipe} onApplyFix={applyRecipeFix} onSuggestImprovement={suggestImprovement} onFetchPhoto={fetchPhoto} onRemovePhoto={removePhoto} onCooking={setCooking} pantry={pantry} onPlanned={() => setPlannedHere((n) => n + 1)} toast={toast} />
              ) : null;
            })()}
            {sheet?.kind === 'form' && (
              <RecipeForm
                key={`${sheet.id || 'new'}:${sheet.round || 0}`}
                recipe={sheet.id ? (sheet.draft || recipes.find((x) => x.id === sheet.id)) : null}
                onCancel={() => (sheet.id ? setSheet({ kind: 'detail', id: sheet.id }) : closeSheet())}
                onSave={saveRecipe}
                onUnsaved={setFormUnsaved}
                laidOver={Boolean(sheet.draft)}
              />
            )}
            {sheet?.kind === 'trash' && (
              <TrashSheet onRestore={restoreRecipe} onClose={closeSheet} />
            )}
            {sheet?.kind === 'audit' && (
              <>
                <p className="sheet-sub">{auditRows.length} recipe{auditRows.length === 1 ? '' : 's'} with flags</p>
                {auditRows.length ? auditRows.map(({ r, issues }) => (
                  <div className="auditrow" key={r.id}>
                    <h4>
                      {issues.some((i) => i.sev === 'error') && <span className="flagdot">● </span>}
                      {r.title}
                    </h4>
                    {issues.map((i, idx) => (
                      <div className={`vcheck v-${i.sev}`} key={idx}>
                        <span className={`vbadge vb-${i.sev}`}>{i.sev}</span>{i.msg}
                      </div>
                    ))}
                  </div>
                )) : <p className="emptyhint">Nothing flagged — the whole box passes validation.</p>}

                {neverAudited.length > 0 && (
                  <div className="auditnever">
                    <h3>Never reviewed by a model</h3>
                    <p className="emptyhint">
                      {neverAudited.length} of {recipes.length} recipe{recipes.length === 1 ? '' : 's'}.
                      Oldest first — open one and use Audit to have a provider read it.
                    </p>
                    <ul>
                      {neverAudited.slice(0, 12).map((r) => (
                        <li key={r.id}>
                          <button type="button" className="linkish"
                                  onClick={() => { closeSheet(); openDetail(r.id); }}>
                            {r.title}
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="sheet-actions"><button className="btn" onClick={closeSheet}>Close</button></div>
              </>
            )}
            </Sheet>
          </Suspense>
        );
      })()}

      <div className={`toast ${toastMsg ? 'show' : ''} ${toastAction ? 'has-action' : ''}`} role="status">
        {toastMsg}
        {toastAction && (
          <button type="button" className="toast-action"
                  onClick={() => runToastAction(toastAction)}>
            {toastAction.label}
          </button>
        )}
      </div>
    </div>
  );
}
