// Client-side mirror of core/llm.py's FREE_PROVIDERS and labels, and the
// families the server reports.
//
// It exists so the UI can name which provider will look at something *before*
// the call happens — "Checked by Gemini, next: Mistral" on a recipe audit. The
// server still picks authoritatively; this only previews.
//
// A hand-kept mirror drifts, and this one had: it was written against
// `server/providers.js`, a file deleted when the per-app deployments went, and
// still listed four providers after Cloudflare and OpenRouter were added. Two
// consequences, both visible — the UI announced "every provider has had a
// turn" with two still unused, and `providerLabel('cloudflare')` fell through
// to its default and labeled a Cloudflare audit "Groq".
//
// providers.test.js now derives the expected values from core/llm.py and fails
// on any difference, so the next provider added on the server breaks this file
// rather than quietly outdating it.
//
// The families are not kept here at all any more (AI review Nov 19). A copy of
// the server's hand table called NVIDIA "GLM" while the server ran Mistral
// Large 4 there, because a model id is a setting this file cannot see. The
// server now reads each family from the id it runs and sends it
// (GET /api/kitchen/generate/providers); `loadFamilies` asks once. Until it
// answers, each provider counts as its own family.
import { api } from './api.js';

export const FREE_PROVIDERS = [
  'groq', 'gemini', 'cerebras', 'mistral', 'cloudflare', 'openrouter',
  'nvidia', 'opencode', 'ollama',
];

const PROVIDER_LABELS = {
  groq: 'Groq',
  gemini: 'Gemini',
  cerebras: 'Cerebras',
  mistral: 'Mistral',
  cloudflare: 'Cloudflare Workers AI',
  openrouter: 'OpenRouter',
  nvidia: 'NVIDIA NIM',
  opencode: 'OpenCode Zen',
  ollama: 'Ollama Cloud',
  claude: 'Claude',
};

let families = {};

/** Families as the server reported them: `[{ id, family }]`. */
export function setFamilies(providers) {
  const next = {};
  for (const p of providers || []) {
    if (p && p.id && p.family) next[p.id] = p.family;
  }
  families = next;
}

/** Ask the server once; a failure leaves each provider its own family. */
let asked = null;
export function loadFamilies() {
  if (!asked) {
    asked = Promise.resolve()
      .then(() => api.freeProviders())
      .then((body) => setFamilies(body && body.providers))
      .catch(() => { asked = null; });
  }
  return asked;
}

export function familyOf(p) {
  return families[p] || p;
}

export function providerLabel(p) {
  return PROVIDER_LABELS[p] || 'Groq';
}

// Which free provider should check something next, given the ones that have
// already weighed in. Null once every free provider has had a turn.
export function nextUnusedProvider(alreadyTried) {
  const remaining = FREE_PROVIDERS.filter((p) => !alreadyTried.includes(p));
  if (!remaining.length) return null;
  const triedFamilies = new Set(alreadyTried.map(familyOf));
  return remaining.find((p) => !triedFamilies.has(familyOf(p))) || remaining[0];
}
