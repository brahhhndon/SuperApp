#!/usr/bin/env node
/**
 * Scope one section's stylesheet under `.section-<name>`.
 *
 *     node scripts/scope-section-css.mjs <source.css> <section> <out.css>
 *
 * Three apps' stylesheets are about to share one document. dining prefixes
 * almost every class with `.dn-`; kitchen prefixes nothing at all — `.wrap`,
 * `.card`, `.tab`, `.masthead` — and also styles bare `input`, `select` and
 * `textarea`, which would reach into the other two sections and restyle their
 * forms. Two class names collide outright (`.on`, `.open`).
 *
 * Scoping every rule solves all of that at once, and does it without touching
 * the markup: a component keeps using `className="card"` and the selector
 * becomes `.section-kitchen .card`.
 *
 * Real parsing, not a regex. Selectors here contain commas inside `:is()` and
 * `:not()`, descendant combinators, and attribute selectors with braces in
 * their values — all of which defeat the obvious search-and-replace, quietly,
 * on a handful of rules nobody would check.
 *
 * Three kinds of rule get special treatment:
 *
 *   - `*`, `html`, `body` are dropped. They cannot be meaningfully scoped —
 *     `.section-x body` matches nothing — and `web/src/shared/tokens.css`
 *     already owns the document-level reset, background and font.
 *   - `@import` is dropped. tokens.css imports every face all three sections
 *     use, and a second import of the same Google Fonts URL is a wasted request.
 *   - `@keyframes` and `:root` are left alone. Animation names and custom
 *     properties are not selectors and scoping them would break the references.
 */

import { readFileSync, writeFileSync } from 'node:fs';
import postcss from 'postcss';

const DROPPED_SELECTORS = new Set(['*', 'html', 'body', ':root', '*, *::before, *::after']);

function scopeSelector(selector, scope) {
  const trimmed = selector.trim();
  if (DROPPED_SELECTORS.has(trimmed)) return null;

  // `body.something` and `html.x` are real rules that should survive as a
  // scoped element — the section root carries the class instead.
  if (/^(html|body)\b/.test(trimmed)) {
    const rest = trimmed.replace(/^(html|body)/, '').trim();
    return rest ? `${scope}${rest}` : null;
  }
  return `${scope} ${trimmed}`;
}

export function scopeCss(css, section) {
  // A class on the section's own wrapper, NOT `[data-section]` on <html>.
  //
  // Those look equivalent and are not. The palette has to live on the document
  // element, because <html> and <body> paint the page background — but scoping
  // the section's *rules* there means `[data-section="kitchen"] input` matches
  // every input in the document, the shell's included. kitchen styles bare
  // input, select and textarea, so that is a live trap: add a search box to the
  // nav and it silently inherits one section's form styling.
  //
  // Scoping to `.section-kitchen` keeps the rules inside the subtree that
  // actually belongs to the section, and leaves the palette where it must be.
  const scope = `.section-${section}`;
  const root = postcss.parse(css);
  const dropped = { selectors: [], atRules: [] };

  root.walkAtRules((rule) => {
    if (rule.name === 'import') {
      dropped.atRules.push(`@import ${rule.params}`);
      rule.remove();
    }
  });

  root.walkRules((rule) => {
    // Inside @keyframes the "selectors" are offsets (`from`, `50%`) — not
    // selectors at all, and scoping them produces a stylesheet that parses and
    // animates nothing.
    if (rule.parent && rule.parent.type === 'atrule' && /keyframes$/.test(rule.parent.name)) {
      return;
    }
    const scoped = rule.selectors.map((s) => scopeSelector(s, scope)).filter(Boolean);
    if (scoped.length === 0) {
      dropped.selectors.push(rule.selector);
      rule.remove();
      return;
    }
    rule.selectors = scoped;
  });

  return { css: root.toString(), dropped };
}

const [, , source, section, out] = process.argv;
if (!source || !section || !out) {
  console.error('usage: scope-section-css.mjs <source.css> <section> <out.css>');
  process.exit(2);
}

const original = readFileSync(source, 'utf8');
const { css, dropped } = scopeCss(original, section);

const header = `/* Scoped to .section-${section} by scripts/scope-section-css.mjs.
 *
 * Generated from ${source.split('/').slice(-4).join('/')} — edit that and re-run,
 * or edit here and accept that the two have diverged.
 *
 * Every selector is prefixed with the section's wrapper class so three
 * stylesheets can share one document. Deliberately a class on the wrapper
 * rather than [data-section] on <html>: the latter would scope to the whole
 * document, and kitchen's bare input/select/textarea rules would reach the
 * shell's chrome.
 * Dropped, because web/src/shared/tokens.css owns them:
 *   ${dropped.selectors.length ? dropped.selectors.join(', ') : '(no document-level rules)'}
 *   ${dropped.atRules.length ? dropped.atRules.join(', ') : '(no @import)'}
 */

`;

writeFileSync(out, header + css);
console.log(`scoped ${source} -> ${out}`);
console.log(`  dropped selectors: ${dropped.selectors.join(', ') || 'none'}`);
console.log(`  dropped at-rules : ${dropped.atRules.join(', ') || 'none'}`);
