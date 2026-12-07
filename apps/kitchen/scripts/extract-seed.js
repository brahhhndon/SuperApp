#!/usr/bin/env node
// Extracts the 60-recipe dataset baked into the original recipe-box.html artifact.
//
// The artifact's own load() function runs 11 sequential enrichment passes (fill in
// prep/cook estimates, equipment, time-savers, ingredients/instructions, passive time,
// timelines, tools) against whatever base recipes exist. Rather than re-deriving that
// merge logic by hand and risking a mismatch, this script runs the artifact's actual
// <script> body in a sandboxed vm with document/window stubbed out, lets load() run to
// completion (window.storage is undefined, so it falls through to the seed() defaults —
// exactly like a fresh browser with no saved state), and reads back the resulting
// state.recipes. That guarantees the extracted data matches what the live app produces.
import { readFileSync, writeFileSync } from 'node:fs';
import vm from 'node:vm';
import crypto from 'node:crypto';

const [, , htmlPathArg, outPathArg] = process.argv;
const htmlPath = htmlPathArg || new URL('../recipe-box.html', import.meta.url).pathname;
const outPath = outPathArg || new URL('../seed/recipes.json', import.meta.url).pathname;

const html = readFileSync(htmlPath, 'utf8');
const scriptMatch = html.match(/<script>([\s\S]*)<\/script>/);
if (!scriptMatch) {
  console.error('Could not find a <script> block in', htmlPath);
  process.exit(1);
}
let code = scriptMatch[1];

// Replace the real init IIFE with one that captures the fully-enriched `state` on a
// `var` (which — unlike `let`/`const` — becomes a property of the vm's global object,
// so we can read it back from outside after the script runs). `render()` and the DOM
// wiring after it are dropped; we only need the data.
const initRe = /\(async\(\)=>\{ await load\(\); await loadPantry\(\); render\(\); \}\)\(\);\s*$/;
if (!initRe.test(code)) {
  console.error('Expected init IIFE not found — recipe-box.html may have changed shape. Aborting rather than guessing.');
  process.exit(1);
}
code = code.replace(initRe, 'var __ready = (async()=>{ await load(); await loadPantry(); return state; })();');

// A permissive stand-in for `document`/DOM elements: any property read returns a
// callable/gettable proxy, any property write is accepted silently. The artifact only
// touches the DOM for rendering side effects we don't need — we just need its data
// tables and enrichment functions to run without throwing.
function makeStub() {
  const target = function stub() {};
  const handler = {
    get(t, prop) {
      if (prop === Symbol.toPrimitive || prop === 'then' || prop === 'constructor') return undefined;
      if (!(prop in t)) t[prop] = makeStub();
      return t[prop];
    },
    set(t, prop, value) {
      t[prop] = value;
      return true;
    },
    apply() {
      return makeStub();
    },
  };
  return new Proxy(target, handler);
}

const sandbox = {
  document: makeStub(),
  window: { storage: undefined }, // undefined -> load()'s try/catch falls back to seed()
  console,
  // load() fires an un-awaited save() in the background after building state; give it
  // harmless timers so that detached call doesn't crash the process with an unhandled
  // rejection after we've already read back the data we need.
  setTimeout: () => 0,
  clearTimeout: () => {},
};
vm.createContext(sandbox);

try {
  vm.runInContext(code, sandbox, { filename: 'recipe-box-extracted.js' });
} catch (err) {
  console.error('Sandboxed script threw before reaching the init IIFE:', err);
  process.exit(1);
}

const state = await sandbox.__ready;
const recipes = state.recipes;

if (!Array.isArray(recipes) || recipes.length === 0) {
  console.error('Extraction produced no recipes.');
  process.exit(1);
}

const mapped = recipes.map((r) => ({
  id: crypto.randomUUID(),
  title: r.title,
  category: r.cat,
  status: r.status,
  cuisine: r.cuisine,
  protein: r.protein,
  prep_time: r.prepTime ?? null,
  cook_time: r.cookTime ?? null,
  passive_time: r.passiveTime || 0,
  passive_why: r.passiveWhy || '',
  servings: r.servings ?? null,
  difficulty: r.difficulty || '',
  rating: r.rating || 0,
  favorite: !!r.fav,
  url: r.url || '',
  notes: r.notes || '',
  swaps: r.swaps || '',
  time_saver: r.timeSaver || '',
  ingredients: r.ingredients || '',
  instructions: r.instructions || '',
  equipment: r.equipment || [],
  tools: r.tools || [],
  steps: (r.steps || []).map((s) => ({ t_minus: s.t, label: s.l, kind: s.h || '' })),
}));

// Diagnostics rather than a hard assertion for the sparse tables — not every recipe has
// a timeline, time-saver, or written-out ingredients ("idea only" is a valid state in
// this app), but every recipe must have come through enrichEstimates/enrichEquipment,
// which always set a fallback.
const missingEstimate = mapped.filter((r) => r.prep_time == null || r.cook_time == null || r.servings == null || !r.difficulty);
const missingEquipment = mapped.filter((r) => !r.equipment.length);
const withFullContent = mapped.filter((r) => r.ingredients && r.instructions);
const withSteps = mapped.filter((r) => r.steps.length);
const withTools = mapped.filter((r) => r.tools.length);

console.log(`${mapped.length} recipes extracted, ${missingEstimate.length} missing joins (prep/cook/servings/difficulty)`);
console.log(`  equipment missing on: ${missingEquipment.length}`);
console.log(`  full ingredients+instructions: ${withFullContent.length} (rest are "idea only" by design)`);
console.log(`  with a prep timeline: ${withSteps.length}, with a tools list: ${withTools.length}`);

if (missingEstimate.length || missingEquipment.length) {
  console.error('Unexpected: enrichEstimates/enrichEquipment guarantee a fallback for every recipe. Aborting.');
  process.exit(1);
}

writeFileSync(outPath, JSON.stringify(mapped, null, 2) + '\n');
console.log(`Wrote ${outPath}`);
