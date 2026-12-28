import { Suspense, lazy, useRef, useState } from 'react';
import { coverLine, isHeading } from '@kitchen-lib/matcher.js';
import { validateRecipe } from '@kitchen-lib/validate.js';
import { fmtTime, needToBuy } from '../utils.js';
import { VEG_PICKS, PROTEIN_PICKS, STATUSES } from '../constants.js';
import { api } from '../api.js';
import { pantryChange } from '../edits.js';
import { providerLabel, nextUnusedProvider } from '../providers.js';
import InstructionSteps from './InstructionSteps.jsx';
import Fold from '../../../shared/Fold.jsx';

// Loaded with the first preview, as the Recipe Box's own sheet is (App.jsx).
const Sheet = lazy(() => import('../../../shared/Sheet.jsx'));

const DEFAULT_PANTRY_STAPLES = ['olive oil', 'neutral oil', 'butter', 'garlic', 'onion', 'lemon', 'lime', 'salt',
  'black pepper', 'soy sauce', 'rice vinegar', 'honey', 'flour', 'sugar', 'brown sugar', 'eggs', 'rice',
  'pasta', 'chicken broth', 'canned tomatoes', 'sesame oil', 'cumin', 'paprika', 'chili powder', 'oregano',
  'cinnamon', 'baking soda', 'baking powder', 'vanilla', 'Greek yogurt', 'parmesan'];

function matchRecipes(recipes, pantry) {
  const onHand = [...pantry.veg, ...pantry.protein];
  const staples = pantry.pantry;
  if (!onHand.length) return [];
  const out = [];
  recipes.forEach((r) => {
    if (!r.ingredients) return;
    const lines = r.ingredients.split('\n').map((l) => l.trim())
      .filter((l) => l && !isHeading(l));
    if (!lines.length) return;
    const have = [], need = [];
    let usesOnHand = 0;
    lines.forEach((l) => {
      const c = coverLine(l, onHand, staples);
      if (!c) return;
      if (c.usesOnHand) usesOnHand++;
      if (c.covered) have.push(l); else need.push(l);
    });
    if (usesOnHand === 0) return;
    const pct = Math.round((have.length / (have.length + need.length)) * 100);
    out.push({ r, have, need, usesOnHand, pct });
  });
  return out.sort((a, b) => b.usesOnHand - a.usesOnHand || b.pct - a.pct).slice(0, 8);
}

function CritiqueBadge({ critique, onApplyFix }) {
  if (!critique) return null;
  return critique.ok ? (
    <div className="havelist" style={{ marginTop: 4 }}>✓ Confirmed by {providerLabel(critique.provider)}{critique.note ? `: ${critique.note}` : ''}</div>
  ) : (
    <div className="needlist" style={{ marginTop: 4 }}>
      ⚠ {providerLabel(critique.provider)} flagged: {critique.note}
      {critique.fix && onApplyFix && (
        <div><button className="btn" style={{ marginTop: 6 }} onClick={onApplyFix}>Apply fix</button></div>
      )}
    </div>
  );
}

function PantryGroup({ foldId, title, extraAction, items, onRemove, addLabel, onAdd, picks, picked, onTogglePick }) {
  const [text, setText] = useState('');
  const body = (
    <>
      <div className="haves">
        {items.length ? items.map((item, i) => (
          <span className="have" key={item + i}>
            {item}
            <button aria-label={`Remove ${item}`} onClick={() => onRemove(i)}>×</button>
          </span>
        )) : <span className="emptyhint">Nothing added yet.</span>}
      </div>
      <div className="addrow">
        <input
          autoComplete="off"
          type="text" aria-label={addLabel} placeholder={addLabel} value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && text.trim()) { onAdd(text.trim()); setText(''); } }}
        />
        <button className="btn" onClick={() => { if (text.trim()) { onAdd(text.trim()); setText(''); } }}>Add</button>
      </div>
      {picks && (
        <div className="picklist">
          {picks.map((p) => (
            <button key={p} className={`pick ${picked.includes(p) ? 'on' : ''}`} onClick={() => onTogglePick(p)}>{p}</button>
          ))}
        </div>
      )}
    </>
  );
  // With a foldId it is a card that folds (2026-10-28), remembered
  // under that id, not its heading; without one it sits inside a card
  // (Pantry staples) and only lists.
  if (!foldId) return <div className="pgroup">{body}</div>;
  return (
    <Fold id={`kitchen:${foldId}`} className="pgroup"
      title={title} aside={extraAction}>
      {body}
    </Fold>
  );
}

export default function MakeSomethingTab({ recipes, pantry, setPantry, onOpenRecipe, onSaveGenerated, toast }) {
  const [results, setResults] = useState(null); // {type, items} | null
  const [loading, setLoading] = useState(null); // 'ideas' | 'components' | null
  const [viewing, setViewing] = useState(null); // generated recipe being previewed
  const [previewed, setPreviewed] = useState(false);
  if (viewing && !previewed) setPreviewed(true);
  const [useClaude, setUseClaude] = useState(false); // false = free (server picks which provider), true = Claude (paid)
  const [focus, setFocus] = useState(''); // "Suggest new meals" only — hero ingredient/dish to center dinners on
  const [shoppingMode, setShoppingMode] = useState('open'); // "Suggest new meals" only — 'open' | 'strict'
  const [targetItems, setTargetItems] = useState([]); // "Use up single items" only — specific on-hand items to prioritize
  const [validating, setValidating] = useState(null); // idx of the suggestion currently being validated

  // Item by item (Nov 14): only what this tap added or took off goes to the
  // server, so the other phone's edits made meanwhile stay, and the answer (the
  // list as the server now has it, both phones' edits in) replaces ours. Only
  // the latest tap's answer is shown, so two quick taps cannot land out of order.
  const sent = useRef(0);
  const persist = (next) => {
    const change = pantryChange(pantry, next);
    setPantry(next);
    if (!change.any) return;
    sent.current += 1;
    const mine = sent.current;
    api.patchPantry({ add: change.add, remove: change.remove })
      .then((fresh) => { if (fresh && mine === sent.current) setPantry(fresh); })
      .catch(() => {
        toast('Could not save your kitchen list');
        api.getPantry().then((fresh) => { if (fresh && mine === sent.current) setPantry(fresh); }).catch(() => {});
      });
  };

  const addItem = (kind, item) => persist({ ...pantry, [kind]: [...pantry[kind], item] });
  const removeItem = (kind, i) => persist({ ...pantry, [kind]: pantry[kind].filter((_, idx) => idx !== i) });
  const togglePick = (kind, item) => {
    const cur = pantry[kind];
    persist({ ...pantry, [kind]: cur.includes(item) ? cur.filter((x) => x !== item) : [...cur, item] });
  };
  const clearVeg = () => persist({ ...pantry, veg: [] });
  const resetPantryStaples = () => persist({ ...pantry, pantry: [...DEFAULT_PANTRY_STAPLES] });

  const handleMatch = () => {
    const items = matchRecipes(recipes, pantry);
    setResults({ type: 'match', items });
  };

  const runGenerate = async (kind) => {
    if (!pantry.veg.length && !pantry.protein.length) {
      setResults({ type: kind, items: [], empty: 'Add some produce or proteins first.' });
      return;
    }
    setLoading(kind);
    setResults(null);
    try {
      const onHand = [...pantry.veg, ...pantry.protein];
      const existingTitles = recipes.map((r) => r.title);
      const criteria = kind === 'ideas'
        ? { focus: focus.trim() || undefined, shoppingMode }
        : { focus: targetItems.length ? targetItems.join(', ') : undefined };
      const body = { onHand, pantryStaples: pantry.pantry, existingTitles, provider: useClaude ? 'claude' : 'free', ...criteria };
      const { provider: usedProvider, items } = kind === 'ideas' ? await api.generateIdeas(body) : await api.generateComponents(body);
      if (!Array.isArray(items) || !items.length) throw new Error('empty');
      setResults({ type: kind, items: items.map((it) => ({ ...it, __provider: usedProvider })) });
    } catch (err) {
      console.error(err);
      setResults({
        type: kind, items: [],
        empty: `Could not generate ${kind === 'ideas' ? 'ideas' : 'components'} right now. Try again in a moment.`,
      });
    } finally {
      setLoading(null);
    }
  };

  const validateSuggestion = async (g, idx) => {
    setValidating(idx);
    try {
      const critiques = g.critiques || [];
      const critique = await api.validateGenerated({
        recipe: { title: g.title, ingredients: g.ingredients, instructions: g.instructions },
        provider: g.__provider,
        alreadyChecked: critiques.map((c) => c.provider),
      });
      setResults((r) => {
        if (!r) return r;
        const items = [...r.items];
        items[idx] = { ...items[idx], critiques: [...critiques, critique] };
        return { ...r, items };
      });
    } catch (err) {
      console.error(err);
      toast('Could not validate that suggestion just now.');
    } finally {
      setValidating(null);
    }
  };

  // Applies an AI-proposed correction from a "Validate" critique — never automatic,
  // only ever triggered by clicking "Apply fix" after reviewing it. The suggestion only
  // lives in this component's state until saved, so applying a fix is just a local
  // state update, not a server call.
  const applySuggestionFix = (idx, fix) => {
    setResults((r) => {
      if (!r) return r;
      const items = [...r.items];
      items[idx] = { ...items[idx], ingredients: fix.ingredients, instructions: fix.instructions };
      return { ...r, items };
    });
    toast('Fix applied — review before saving.');
  };

  const setSuggestionStatus = (idx, status) => {
    setResults((r) => {
      if (!r) return r;
      const items = [...r.items];
      items[idx] = { ...items[idx], __status: status };
      return { ...r, items };
    });
  };

  const saveGenerated = (g, idx) => {
    onSaveGenerated(g, g.__status || 'Want to try');
    setResults((r) => {
      if (!r) return r;
      const items = [...r.items];
      items[idx] = { ...items[idx], __saved: true };
      return { ...r, items };
    });
  };

  const onHand = [...pantry.veg, ...pantry.protein];
  const staples = pantry.pantry;

  return (
    <div>
      <p className="tagline" style={{ margin: '18px 0 0' }}>
        Tell it what is in the fridge and freezer. It matches your saved recipes first, then suggests new ideas for whatever they do not cover.
      </p>

      <PantryGroup
        foldId="pantry-produce"
        title="Farm share & produce"
        extraAction={<button type="button" className="btn btn-ghost" onClick={clearVeg}>Clear for new share</button>}
        items={pantry.veg}
        onRemove={(i) => removeItem('veg', i)}
        addLabel="Type anything — kohlrabi, garlic scapes…"
        onAdd={(item) => addItem('veg', item)}
        picks={VEG_PICKS}
        picked={pantry.veg}
        onTogglePick={(p) => togglePick('veg', p)}
      />

      <PantryGroup
        foldId="pantry-proteins"
        title="Proteins"
        items={pantry.protein}
        onRemove={(i) => removeItem('protein', i)}
        addLabel="Add a protein"
        onAdd={(item) => addItem('protein', item)}
        picks={PROTEIN_PICKS}
        picked={pantry.protein}
        onTogglePick={(p) => togglePick('protein', p)}
      />

      <Fold id="kitchen:pantry-staples" className="pgroup" title="Pantry staples"
        aside={<button type="button" className="btn btn-ghost" onClick={resetPantryStaples}>Reset to defaults</button>}>
        <p className="emptyhint">Assumed on hand — these never show up in the shopping gap.</p>
        <PantryGroup
          title="" items={pantry.pantry} onRemove={(i) => removeItem('pantry', i)}
          addLabel="Add a staple" onAdd={(item) => addItem('pantry', item)}
        />
      </Fold>

      <Fold id="kitchen:search-criteria" className="pgroup" title="Search criteria">
        <p className="emptyhint">Optional, for “Suggest new meals”.</p>
        <div className="addrow">
          <input
            autoComplete="off"
            type="text"
            aria-label="Center suggestions on a specific ingredient or dish"
            placeholder="Center this on… e.g. eggplant"
            value={focus}
            onChange={(e) => setFocus(e.target.value)}
          />
        </div>
        {/* Wraps. These two labels come to 363px side by side, which does not
            fit a 375px screen and pushed the whole page sideways. */}
        <div className="modechips">
          <button
            className="chip" aria-pressed={shoppingMode === 'open'} style={{ borderRadius: 3 }}
            title="Suggestions can call for a few extra ingredients from the store"
            onClick={() => setShoppingMode('open')}
          >
            OK to buy a few things
          </button>
          <button
            className="chip" aria-pressed={shoppingMode === 'strict'} style={{ borderRadius: 3 }}
            title="Suggestions must use only what's already on hand or in the pantry"
            onClick={() => setShoppingMode('strict')}
          >
            Use only what I have
          </button>
        </div>
      </Fold>

      <PantryGroup
        foldId="pantry-use-up"
        title="Items to use up "
        extraAction={<span className="emptyhint" style={{ fontWeight: 400 }}>(optional, for "Use up single items")</span>}
        items={targetItems}
        onRemove={(i) => setTargetItems(targetItems.filter((_, idx) => idx !== i))}
        addLabel="Type an item to target, or pick from what's on hand"
        onAdd={(item) => setTargetItems([...targetItems, item])}
        picks={onHand}
        picked={targetItems}
        onTogglePick={(p) => setTargetItems(targetItems.includes(p) ? targetItems.filter((x) => x !== p) : [...targetItems, p])}
      />

      <div style={{ display: 'flex', gap: 6, margin: '22px 0 6px', flexWrap: 'wrap' }}>
        <button className="chip" aria-pressed={!useClaude} style={{ borderRadius: 3 }} onClick={() => setUseClaude(false)}>
          Free
        </button>
        <button
          className="chip"
          aria-pressed={useClaude}
          style={{ borderRadius: 3 }}
          onClick={() => setUseClaude(true)}
          title="Spends ANTHROPIC_API_KEY credits"
        >
          Claude (uses credits)
        </button>
      </div>
      {!useClaude && (
        <p className="emptyhint" style={{ margin: '0 0 6px' }}>
          A free provider suggests. Validate any suggestion you're considering — each click checks with a provider that hasn't looked at it yet.
        </p>
      )}
      <div style={{ display: 'flex', gap: 8, margin: '0 0 6px', flexWrap: 'wrap' }}>
        <button className="btn btn-primary" onClick={handleMatch}>Match my recipes</button>
        <button className="btn" onClick={() => runGenerate('ideas')} disabled={loading === 'ideas'}>Suggest new meals</button>
        <button className="btn" onClick={() => runGenerate('components')} disabled={loading === 'components'}>Use up single items</button>
      </div>

      <div id="makeResults">
        {loading && (
          <p className="spinner">
            {loading === 'ideas' ? 'Thinking about what to do with those…' : 'Looking for things to turn into sauces and pickles…'}
          </p>
        )}

        {!loading && results && results.type === 'match' && (
          results.items.length ? (
            <>
              <p className="rail-title" style={{ margin: '18px 0 12px' }}>Matches ({results.items.length})</p>
              {results.items.map((s) => (
                <div className="sugg" key={s.r.id}>
                  <h2 className="sugg-title">{s.r.title}</h2>
                  <div className="srcline">From your box · {s.r.cuisine} · Prep {fmtTime(s.r.prepTime)} · Cook {fmtTime(s.r.cookTime)}</div>
                  <div className="matchbar"><span style={{ width: `${s.pct}%` }} /></div>
                  <div className="havelist"><b>Have {s.have.length}</b> — uses {s.usesOnHand} of your on-hand items</div>
                  {s.need.length
                    ? <div className="needlist"><b>Need {s.need.length}:</b> {s.need.map((n) => n.replace(/^[\d/¼½¾.\s-]+/, '')).join(', ').slice(0, 180)}</div>
                    : <div className="havelist"><b>Nothing to buy.</b></div>}
                  <div className="btnrow"><button className="btn" onClick={() => onOpenRecipe(s.r.id)}>Open recipe</button></div>
                </div>
              ))}
            </>
          ) : <p className="emptyhint">No saved recipes make good use of what you have on hand yet.</p>
        )}

        {!loading && results && (results.type === 'ideas' || results.type === 'components') && (
          results.empty ? <p className="emptyhint">{results.empty}</p> : (
            <>
              <p className="rail-title" style={{ margin: '18px 0 12px' }}>
                {results.type === 'ideas' ? `New ideas (${results.items.length})` : `Components (${results.items.length}) — small batches that keep`}
              </p>
              {results.items.map((g, idx) => {
                const need = needToBuy(g, onHand, staples);
                const issues = validateRecipe(Object.assign({ cat: results.type === 'ideas' ? 'Dinner' : 'Component' }, g)).filter((i) => i.sev !== 'ok');
                return (
                  <div className={`sugg ${results.type === 'ideas' ? 'new' : 'comp'}`} key={idx}>
                    <h2 className="sugg-title">{g.title}</h2>
                    {results.type === 'ideas' ? (
                      <div className="srcline">New idea · {g.cuisine || ''} · Prep {fmtTime(g.prepTime)} · Cook {fmtTime(g.cookTime)}{g.passiveTime ? ` · Wait ${fmtTime(g.passiveTime)}` : ''}</div>
                    ) : (
                      <div className="srcline">Component · {fmtTime((g.prepTime || 0) + (g.cookTime || 0))} active{g.passiveTime ? ` · ${fmtTime(g.passiveTime)} wait` : ''}</div>
                    )}
                    {results.type === 'ideas' && g.why && <div style={{ fontSize: 13.5, marginBottom: 9 }}>{g.why}</div>}
                    {results.type === 'components' && g.uses && <div className="usesline"><b>Clears:</b> {g.uses}</div>}
                    {results.type === 'components' && g.keeps && <div className="keepsline"><b>Keeps:</b> {g.keeps}</div>}
                    {results.type === 'components' && g.pairs && <div style={{ fontSize: 13.5, margin: '7px 0' }}><b>Use it on:</b> {g.pairs}</div>}
                    {need.length
                      ? <div className="needlist"><b>Need to buy:</b> {need.map((n) => n.replace(/^[\d/¼½¾.\s-]+/, '')).join(', ').slice(0, 150)}</div>
                      : <div className="havelist"><b>Nothing to buy.</b></div>}
                    {issues.length
                      ? <div className="needlist" style={{ marginTop: 6 }}>⚠ {issues.length} validation flag{issues.length > 1 ? 's' : ''}</div>
                      : <div className="havelist" style={{ marginTop: 6 }}>✓ Passes validation</div>}
                    {(g.critiques || []).map((c, ci) => (
                      <CritiqueBadge critique={c} key={ci} onApplyFix={c.fix ? () => applySuggestionFix(idx, c.fix) : undefined} />
                    ))}
                    {g.__provider !== 'claude' && (() => {
                      const checkedBy = [g.__provider, ...(g.critiques || []).map((c) => c.provider)];
                      const next = nextUnusedProvider(checkedBy);
                      return next && (
                        <button
                          className="btn" style={{ marginTop: 6 }}
                          disabled={validating === idx}
                          onClick={() => validateSuggestion(g, idx)}
                        >
                          {validating === idx ? 'Validating…' : `Validate with ${providerLabel(next)}`}
                        </button>
                      );
                    })()}
                    <div className="btnrow">
                      <button className="btn" onClick={() => setViewing(g)}>See full recipe</button>
                      {!g.__saved && (
                        <select
                          aria-label="Status to save with"
                          value={g.__status || 'Want to try'}
                          onChange={(e) => setSuggestionStatus(idx, e.target.value)}
                        >
                          {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
                        </select>
                      )}
                      <button className="btn btn-primary" disabled={g.__saved} onClick={() => saveGenerated(g, idx)}>
                        {g.__saved ? 'Saved ✓' : `Save as ${g.__status || 'Want to try'}`}
                      </button>
                    </div>
                  </div>
                );
              })}
            </>
          )
        )}
      </div>

      {/* The preview opens in the shared Sheet, as a saved recipe does. */}
      {previewed && (
        <Suspense fallback={null}>
          <Sheet open={Boolean(viewing)} onClose={() => setViewing(null)} title={viewing?.title}
            titleId="kitchen-preview-title" scope="section-kitchen" className="k-sheet" closeLabel="Close preview">
            {viewing && (
              <>
                <p className="sheet-sub">New idea · not saved yet</p>
                <div className="field"><span className="field-label">Ingredients</span><div className="notes">{viewing.ingredients || ''}</div></div>
                <div className="field"><span className="field-label">Instructions</span><InstructionSteps instructions={viewing.instructions} /></div>
                {viewing.critiques?.length > 0 && (
                  <div className="field">
                    <span className="field-label">Second opinion{viewing.critiques.length > 1 ? 's' : ''}</span>
                    {viewing.critiques.map((c, ci) => <CritiqueBadge critique={c} key={ci} />)}
                  </div>
                )}
                <div className="field">
                  <span className="field-label">Validation</span>
                  {validateRecipe(Object.assign({ cat: 'Dinner' }, viewing)).map((i, idx) => (
                    <div className={`vcheck v-${i.sev}`} key={idx}>
                      <span className={`vbadge vb-${i.sev}`}>{i.sev === 'ok' ? 'pass' : i.sev}</span>{i.msg}
                    </div>
                  ))}
                </div>
                <div className="sheet-actions"><button className="btn" onClick={() => setViewing(null)}>Close</button></div>
              </>
            )}
          </Sheet>
        </Suspense>
      )}
    </div>
  );
}
