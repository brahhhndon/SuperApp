import { useEffect, useState } from 'react';
import { CATS, STATUSES, CUISINES, PROTEINS, EQUIPMENT, emptyRecipe } from '../constants.js';

/**
 * `onUnsaved` hears whether something typed here has not been saved, so the sheet can ask before
 * closing. `laidOver`: it opened with an unsaved edit already in it (a save that met a
 * newer copy), so it is unsaved from the start.
 */
export default function RecipeForm({ recipe, onCancel, onSave, onUnsaved, laidOver = false }) {
  const isEdit = !!recipe;
  const [form, setForm] = useState(() => ({ ...emptyRecipe(), ...(recipe || {}) }));
  const [steps, setSteps] = useState(() => [...(recipe?.steps || [])]);
  const now = JSON.stringify([form, steps]);
  const [opened] = useState(now);
  const dirty = laidOver || now !== opened;
  useEffect(() => {
    onUnsaved?.(dirty);
    return () => onUnsaved?.(false);
  }, [onUnsaved, dirty]);
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));

  const toggleEquip = (eq) => {
    const cur = form.equipment || [];
    set({ equipment: cur.includes(eq) ? cur.filter((x) => x !== eq) : [...cur, eq] });
  };

  const updateStep = (i, key, value) => {
    setSteps((s) => s.map((step, idx) => (idx === i ? { ...step, [key]: key === 't' ? (+value || 0) : value } : step)));
  };
  const removeStep = (i) => setSteps((s) => s.filter((_, idx) => idx !== i));
  const addStep = () => setSteps((s) => [...s, { t: 0, l: '', h: '' }]);

  const handleSave = () => {
    const title = (form.title || '').trim();
    if (!title) {
      window.alert('Give it a name first');
      return;
    }
    const tools = Array.isArray(form.tools)
      ? form.tools
      : String(form.tools || '').split(',').map((x) => x.trim()).filter(Boolean);
    onSave({
      ...form,
      title,
      imageUrl: (form.imageUrl || '').trim(),
      tools,
      prepTime: +form.prepTime || 0,
      cookTime: +form.cookTime || 0,
      passiveTime: +form.passiveTime || 0,
      servings: +form.servings || 0,
      rating: +form.rating || 0,
      steps: steps.filter((s) => (s.l || '').trim()),
    });
  };

  return (
    <>
      <p className="sheet-sub">{isEdit ? 'Update what you know' : 'Everything except the name is optional'}</p>

      <label className="field">
        <span className="field-label">Name</span>
        <input autoComplete="off" type="text" value={form.title} placeholder="e.g. Miso-honey salmon with soba" onChange={(e) => set({ title: e.target.value })} />
      </label>
      <label className="field">
        <span className="field-label">Source link</span>
        <input autoComplete="off" type="url" value={form.url} placeholder="https://" onChange={(e) => set({ url: e.target.value })} />
      </label>
      <label className="field">
        <span className="field-label">Photo URL</span>
        <input autoComplete="off" type="url" value={form.imageUrl || ''} placeholder="https://" onChange={(e) => set({ imageUrl: e.target.value })} />
      </label>
      <div className="two">
        <label className="field">
          <span className="field-label">Meal</span>
          <select value={form.cat} onChange={(e) => set({ cat: e.target.value })}>
            {CATS.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label className="field">
          <span className="field-label">Status</span>
          <select value={form.status} onChange={(e) => set({ status: e.target.value })}>
            {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
      </div>
      <div className="two">
        <label className="field">
          <span className="field-label">Cuisine</span>
          <select value={form.cuisine} onChange={(e) => set({ cuisine: e.target.value })}>
            {CUISINES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label className="field">
          <span className="field-label">Main ingredient</span>
          <select value={form.protein} onChange={(e) => set({ protein: e.target.value })}>
            {PROTEINS.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </label>
      </div>
      <div className="three">
        <label className="field">
          <span className="field-label">Prep min</span>
          <input inputMode="numeric" type="number" min="0" value={form.prepTime ?? ''} onChange={(e) => set({ prepTime: e.target.value })} />
        </label>
        <label className="field">
          <span className="field-label">Cook min</span>
          <input inputMode="numeric" type="number" min="0" value={form.cookTime ?? ''} onChange={(e) => set({ cookTime: e.target.value })} />
        </label>
        <label className="field">
          <span className="field-label">Wait min</span>
          <input inputMode="numeric" type="number" min="0" value={form.passiveTime ?? 0} onChange={(e) => set({ passiveTime: e.target.value })} />
        </label>
      </div>
      <label className="field">
        <span className="field-label">Servings</span>
        <input inputMode="numeric" type="number" min="1" value={form.servings ?? ''} onChange={(e) => set({ servings: e.target.value })} />
      </label>
      <div className="two">
        <label className="field">
          <span className="field-label">Difficulty</span>
          <select value={form.difficulty} onChange={(e) => set({ difficulty: e.target.value })}>
            {['Easy', 'Medium', 'Hard'].map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        </label>
        <label className="field">
          <span className="field-label">Rating</span>
          <select value={form.rating} onChange={(e) => set({ rating: e.target.value })}>
            {[0, 1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
      </div>
      <div className="field">
        <span className="field-label">Equipment</span>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {EQUIPMENT.map((eq) => {
            const on = (form.equipment || []).includes(eq);
            return (
              <label
                className="badge"
                key={eq}
                style={{ cursor: 'pointer', ...(on ? { background: 'var(--k-accent)', color: '#2A1B08', borderColor: 'var(--k-accent)' } : {}) }}
              >
                <input type="checkbox" checked={on} onChange={() => toggleEquip(eq)} style={{ marginRight: 4, verticalAlign: 'middle' }} />
                {eq}
              </label>
            );
          })}
        </div>
      </div>
      <div className="field">
        <span className="field-label">
          <input type="checkbox" checked={!!form.fav} onChange={(e) => set({ fav: e.target.checked })} style={{ width: 'auto', marginRight: 6, verticalAlign: 'middle' }} />
          Favorite
        </span>
      </div>
      <label className="field">
        <span className="field-label">Notes</span>
        <textarea value={form.notes} placeholder="What worked, what to change next time" onChange={(e) => set({ notes: e.target.value })} />
      </label>
      <label className="field">
        <span className="field-label">Our swaps</span>
        <textarea value={form.swaps} placeholder="Greek yogurt for sour cream, whole wheat orzo…" onChange={(e) => set({ swaps: e.target.value })} />
      </label>
      <label className="field">
        <span className="field-label">⏱ Time-saver</span>
        <textarea value={form.timeSaver || ''} placeholder="Instant Pot instead of stovetop, marinate the night before…" onChange={(e) => set({ timeSaver: e.target.value })} />
      </label>
      <label className="field">
        <span className="field-label">What you'll need (comma separated)</span>
        <input
          autoComplete="off"
          type="text"
          value={Array.isArray(form.tools) ? form.tools.join(', ') : (form.tools || '')}
          placeholder="Cast iron skillet, large bowl…"
          onChange={(e) => set({ tools: e.target.value })}
        />
      </label>
      <label className="field">
        <span className="field-label">Ingredients</span>
        <textarea value={form.ingredients || ''} placeholder="One per line" style={{ minHeight: 110 }} onChange={(e) => set({ ingredients: e.target.value })} />
      </label>
      <label className="field">
        <span className="field-label">Instructions</span>
        <textarea value={form.instructions || ''} placeholder="Step by step" style={{ minHeight: 140 }} onChange={(e) => set({ instructions: e.target.value })} />
      </label>
      <div className="field">
        <span className="field-label">Prep timeline — minutes before serving</span>
        <div>
          {steps.map((s, i) => (
            <div className="steprow" key={i}>
              <input inputMode="numeric" type="number" min="0" placeholder="min" value={s.t} onChange={(e) => updateStep(i, 't', e.target.value)} />
              <input autoComplete="off" type="text" placeholder="What happens" value={s.l} onChange={(e) => updateStep(i, 'l', e.target.value)} />
              <button className="btn btn-danger" onClick={() => removeStep(i)}>×</button>
            </div>
          ))}
        </div>
        <button className="btn btn-ghost" style={{ marginTop: 4 }} onClick={addStep}>+ Add step</button>
      </div>

      <div className="sheet-actions">
        <button className="btn" onClick={onCancel}>Cancel</button>
        <button className="btn btn-primary" onClick={handleSave}>Save recipe</button>
      </div>
    </>
  );
}
