// Ported verbatim from the recipe-box.html artifact (validateRecipe and its reference
// tables). This is the most-debugged code in the original app — it has a documented
// false-positive history (see MIGRATION-PLAN.md §3). Do not change behavior here without
// running tests/validate.test.js, which encodes that history as regression controls.
import { fmtTime } from './format.js';

/* Tier 1: deterministic structural checks
   Tier 2: reference-table bands for method/temp/time
   Context-aware exceptions included (e.g. acidic batters need more soda). */
export const REF = {
  ovenBands: [
    { cue: /chicken thigh/i, lo: 375, hi: 450, label: 'chicken thighs' },
    { cue: /chicken breast/i, lo: 350, hi: 450, label: 'chicken breasts' },
    { cue: /salmon/i, lo: 350, hi: 450, label: 'salmon' },
  ],
  sousVide: [
    { cue: /chicken/i, lo: 140, hi: 155, label: 'chicken' },
    { cue: /salmon/i, lo: 110, hi: 132, label: 'salmon' },
  ],
};
export const PASSIVE_RE = /(chill|refrigerate|rise|proof|rest|cool|marinate|soak|sit|stand)/i;
const DUR_RE = /(\d+(?:\.\d+)?)\s*(?:-|to|–)?\s*(\d+(?:\.\d+)?)?\s*(hours?|hrs?|minutes?|mins?)/gi;

export function scanDurations(text) {
  const out = [];
  let m;
  DUR_RE.lastIndex = 0;
  while ((m = DUR_RE.exec(text)) !== null) {
    let v = parseFloat(m[2] || m[1]);
    if (/^h/i.test(m[3])) v *= 60;
    out.push({ min: v, text: m[0] });
  }
  return out;
}

export function ovenTemps(text) {
  const out = [];
  const re = /(\d{3})\s*°?F/g;
  let m;
  while ((m = re.exec(text)) !== null) {
    const before = text.slice(Math.max(0, m.index - 55), m.index);
    const after = text.slice(m.index, m.index + 30);
    // skip doneness/internal readings
    if (/internal|reaches|reads|until it|sous vide|circulator/i.test(before)) continue;
    if (/\s*internal/i.test(after)) continue;
    // only count it if a bake/roast/oven cue is nearby
    if (!/bake|roast|oven|preheat|broil|air fry/i.test(before)) continue;
    out.push(+m[1]);
  }
  return out;
}

const POULTRY = /\b(chicken|turkey)\b/i;
const NOT_RAW = /\b(broth|stock|bouillon|soup|fat|seasoning|cooked|rotisserie|leftover|cans?|canned|deli|smoked|bacon|vegan|vegetarian|meatless|plant-based)\b/i;

/** Whether a line of the ingredients is chicken or turkey to cook, whatever Protein says: a recipe filed as "n/a" or
    Pork went unchecked. Not broth, nor what is bought cooked. */
export function rawPoultry(ings) {
  return ings.split('\n').some((line) => POULTRY.test(line) && !NOT_RAW.test(line));
}

export function validateRecipe(r) {
  const issues = [];
  const add = (sev, msg) => issues.push({ sev, msg });
  const steps = (r.instructions || ''), ings = (r.ingredients || '');
  const prep = r.prepTime || 0, cook = r.cookTime || 0, passive = r.passiveTime || 0;

  if (!steps.trim() || !ings.trim()) {
    add('warn', 'No ingredients or instructions yet — idea only.');
    return issues;
  }

  // --- passive time uncounted ---
  steps.split('\n').forEach((line) => {
    if (!PASSIVE_RE.test(line)) return;
    // a line that also describes active cooking isn't unattended waiting
    if (/simmer|boil|saut|fry|sear|bake|roast|grill|stir|cook/i.test(line)) return;
    scanDurations(line).forEach((d) => {
      // "or up to 24 hours" is an optional ceiling, not a required wait
      const at = line.indexOf(d.text);
      const before = line.slice(Math.max(0, at - 14), at).toLowerCase();
      if (/up to|or up|as long as/.test(before)) return;
      if (d.min >= 30 && d.min > passive + cook) {
        add('error', `Step says "${d.text.trim()}" of waiting, but Wait time is only ${fmtTime(passive)}.`);
      }
    });
  });

  // --- food safety ---
  const prot = (r.protein || '').toLowerCase();
  const isSousVide = (r.equipment || []).includes('Sous Vide');
  if ((prot === 'chicken' || prot === 'turkey' || rawPoultry(ings)) && !isSousVide && !/165/.test(steps)) {
    add('error', 'Poultry recipe never states a 165°F doneness check.');
  }
  if (prot === 'salmon' && !isSousVide && !/1[23]\d\s*°?F/.test(steps)) {
    add('warn', 'No internal temp given for salmon (125-130°F moist, 145°F firm).');
  }

  // --- equipment consistency ---
  const CUE = {
    'Air Fryer': /air fry/i, 'Slow Cooker': /slow cooker/i, 'Sous Vide': /sous vide|circulator/i,
    Grill: /\bgrill/i, 'Instant Pot': /instant pot|pressure cook/i, 'Cast Iron': /cast iron/i,
  };
  (r.equipment || []).forEach((eq) => {
    if (CUE[eq] && !CUE[eq].test(steps)) add('warn', `Tagged "${eq}" but the steps never use it.`);
  });

  // --- ingredient cross-reference ---
  const body = steps.toLowerCase();
  const MODIFIER = /\b(cups?|tbsp|tsp|oz|lb|lbs|cans?|large|small|medium|finely|roughly|thinly|chopped|diced|sliced|minced|grated|shredded|fresh|softened|melted|drained|rinsed|divided|halved|peeled|cubed|boneless|skinless|ground|plus|more|optional|taste|into|inch|about|pieces?|and|or|for|the|with|well|room|temperature|packed|warm|cold|dry|neutral|all|purpose)\b/g;
  ings.split('\n').forEach((line) => {
    const l = line.trim().toLowerCase();
    if (!l || /^(dough|filling|syrup|sauce|frosting|for rolling|glaze)\s*:/.test(l)) return;
    const cleaned = l
      .replace(/\([^)]*\)/g, ' ') // drop parentheticals
      .replace(/[\d\/¼½¾.\-]+/g, ' ') // drop quantities
      .replace(MODIFIER, ' ')
      .replace(/[^a-z\s]/g, ' ');
    const words = cleaned.split(/\s+/).filter((w) => w.length >= 3);
    if (!words.length) return;
    const found = words.some((w) => {
      const stem = w.replace(/(ies|es|s)$/, '');
      return body.includes(w) || (stem.length >= 3 && body.includes(stem));
    });
    if (!found) add('warn', `Ingredient may be unused in the steps: "${line.trim().slice(0, 44)}"`);
  });

  // --- oven temp bands ---
  if (/roast|bake/i.test(steps)) {
    REF.ovenBands.forEach((b) => {
      if (!b.cue.test(ings)) return;
      ovenTemps(steps).forEach((t) => {
        if (t < b.lo || t > b.hi) add('warn', `${b.label} at ${t}°F is outside the usual ${b.lo}-${b.hi}°F range.`);
      });
    });
  }

  // --- sous vide bands ---
  if (isSousVide) {
    const found = [...steps.matchAll(/(\d{3})\s*°?F/g)].map((m) => +m[1]);
    REF.sousVide.forEach((b) => {
      if (!b.cue.test(ings)) return;
      const bad = found.filter((f) => f < b.lo || f > b.hi);
      if (bad.length) add('warn', `Sous vide ${b.label}: ${bad.join(', ')}°F outside ${b.lo}-${b.hi}°F.`);
    });
  }

  // --- shrimp overcook ---
  if (/shrimp/i.test(ings)) {
    steps.split('\n').forEach((line) => {
      if (!/per side/i.test(line) || !/shrimp/i.test(line)) return;
      scanDurations(line).forEach((d) => { if (d.min > 4) add('warn', `"${d.text.trim()} per side" is long for shrimp.`); });
    });
  }

  // --- portion sanity ---
  const pm = ings.match(/(\d+(?:\.\d+)?)\s*lb\s+[a-z,\s]*?(chicken|turkey|shrimp|salmon)/i);
  if (pm && r.servings && r.cat !== 'Baking' && r.cat !== 'Dessert') {
    const oz = parseFloat(pm[1]) * 16 / r.servings;
    if (oz < 4 || oz > 9) add('warn', `${oz.toFixed(1)} oz ${pm[2]} per serving (typical is 4-9 oz).`);
  }

  // --- leavening, acid-aware ---
  if (r.cat === 'Baking' || r.cat === 'Dessert') {
    const num = (l) => {
      const f = l.match(/(?:(\d+)\s+)?(\d)\/(\d)/);
      if (f) return (+(f[1] || 0)) + (+f[2] / +f[3]);
      const n = l.match(/(\d+(?:\.\d+)?)/);
      return n ? +n[1] : null;
    };
    let flour = null, soda = null;
    ings.split('\n').forEach((l) => {
      const low = l.toLowerCase(), q = num(l);
      if (q == null) return;
      if (/flour/.test(low) && /cup/.test(low) && flour == null) flour = q;
      if (/baking soda/.test(low)) soda = q;
    });
    // acidic ingredients legitimately require more soda to neutralize
    const acidic = /molasses|buttermilk|brown sugar|yogurt|sour cream|cocoa|vinegar|lemon juice|carrot|banana/i.test(ings);
    if (flour && soda && !acidic && soda / flour > 0.6) {
      add('warn', `${soda} tsp soda per ${flour} cups flour is high without an acidic ingredient.`);
    }
  }

  // --- prep timeline consistency ---
  if (r.steps && r.steps.length) {
    const ts = r.steps.map((s) => s.t);
    const start = Math.max(...ts);
    const active = prep + cook;
    if (active && Math.abs(start - active) > Math.max(8, active * 0.2)) {
      add('warn', `Timeline starts at ${fmtTime(start)} but prep+cook is ${fmtTime(active)}.`);
    }
    for (let i = 1; i < r.steps.length; i++) {
      if (r.steps[i].t >= r.steps[i - 1].t) {
        add('warn', 'Timeline steps are not in descending order.');
        break;
      }
    }
  }

  if (!issues.length) add('ok', 'No issues found.');
  return issues;
}
