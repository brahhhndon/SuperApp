/**
 * The client's copy of the provider list, checked against the server's.
 *
 * This file is a hand-kept mirror of core/llm.py, and it had drifted: written
 * against `server/providers.js` — deleted with the per-app deployments — and
 * still listing four providers after Cloudflare and OpenRouter were added.
 * Both consequences were visible in the UI. It announced that every provider
 * had had a turn with two still unused, and `providerLabel('cloudflare')` fell
 * through to its default, labeling a Cloudflare audit "Groq".
 *
 * So the expectations are read out of core/llm.py rather than written down
 * here. A provider added on the server now breaks this test instead of quietly
 * outdating the file.
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, describe, expect, it } from 'vitest';

import { vi } from 'vitest';

import { api } from './api.js';
import {
  FREE_PROVIDERS, familyOf, loadFamilies, nextUnusedProvider, providerLabel, setFamilies,
} from './providers.js';

vi.mock('./api.js', () => ({ api: { freeProviders: vi.fn() } }));

const LLM_PY = readFileSync(
  resolve(process.cwd(), '../core/llm.py'), 'utf8',
);

/** `FREE_PROVIDERS = ("groq", "gemini", …)` out of the Python. */
function serverProviders() {
  const m = LLM_PY.match(/^FREE_PROVIDERS[^=]*=\s*\(([^)]*)\)/m);
  if (!m) throw new Error('could not find FREE_PROVIDERS in core/llm.py');
  return [...m[1].matchAll(/"([a-z]+)"/g)].map((x) => x[1]);
}

// What GET /api/kitchen/generate/providers answered with the server's Nov 19
// overrides: NVIDIA on Mistral Large 4, Mistral on DeepSeek V4.1 Flash.
const SERVER = [
  { id: 'groq', family: 'gpt-oss-120b' }, { id: 'gemini', family: 'gemini' },
  { id: 'cerebras', family: 'gpt-oss-120b' }, { id: 'mistral', family: 'deepseek' },
  { id: 'cloudflare', family: 'qwen' }, { id: 'openrouter', family: 'nemotron' },
  { id: 'nvidia', family: 'mistral' }, { id: 'opencode', family: 'deepseek' },
  { id: 'ollama', family: 'gemma' },
];
const serverFamilies = () => Object.fromEntries(SERVER.map((p) => [p.id, p.family]));

describe('the mirror matches core/llm.py', () => {
  it('lists exactly the providers the server does, in the same order', () => {
    expect(FREE_PROVIDERS).toEqual(serverProviders());
  });

  it('has a real label for every one of them', () => {
    // The fallback is 'Groq', so a missing entry does not throw — it lies.
    for (const p of serverProviders()) {
      const label = providerLabel(p);
      if (p !== 'groq') {
        expect(label, `${p} falls through to the default label`).not.toBe('Groq');
      }
      expect(label.length).toBeGreaterThan(0);
    }
  });
});

describe('the families come from the server', () => {
  it('holds no family table of its own', () => {
    setFamilies([]);
    // Until the server answers, every provider is its own family.
    expect(familyOf('nvidia')).toBe('nvidia');
    expect(nextUnusedProvider(['groq'])).toBe('gemini');
  });

  it('uses what the server reports, overrides included', async () => {
    api.freeProviders.mockResolvedValue({ providers: SERVER });
    await loadFamilies();
    expect(familyOf('nvidia')).toBe('mistral');
    // Mistral and OpenCode both run DeepSeek: after one, the other is not a
    // second opinion while anything else is left.
    expect(nextUnusedProvider(['groq', 'cerebras', 'gemini', 'mistral'])).not.toBe('opencode');
  });
});

describe('nextUnusedProvider', () => {
  beforeEach(() => setFamilies(SERVER));

  it('prefers a different model family over merely a different provider', () => {
    // Groq and Cerebras are the same model. Asking Cerebras to check Groq's
    // work is asking the same model twice.
    const families = serverFamilies();
    const next = nextUnusedProvider(['groq']);
    expect(families[next]).not.toBe(families.groq);
  });

  it('falls back to a same-family provider once the families run out', () => {
    const families = serverFamilies();
    const distinct = [...new Set(Object.values(families))];
    // One provider from each family except gpt-oss-120b's second member.
    const tried = distinct.map(
      (f) => Object.keys(families).find((p) => families[p] === f),
    );
    const next = nextUnusedProvider(tried);
    expect(next).not.toBeNull();
    expect(tried).not.toContain(next);
  });

  it('returns null only once every provider has had a turn', () => {
    expect(nextUnusedProvider(serverProviders())).toBeNull();
  });

  it('never returns one already tried', () => {
    for (const p of serverProviders()) {
      expect(nextUnusedProvider([p])).not.toBe(p);
    }
  });

  it('offers something after four, which is where the stale list stopped', () => {
    // The bug this file exists for: with four listed, a fifth audit was
    // impossible and the UI said every provider had been used.
    expect(nextUnusedProvider(['groq', 'gemini', 'cerebras', 'mistral'])).not.toBeNull();
  });
});
