// ESLint for the web app (flat config). Phase 1.1 of docs/phases/phase-1-foundation.md.
//
// `react-hooks` recommended is the React Compiler's own rule set: code the
// compiler can't prove safe is reported here instead of being silently left
// unoptimized. Not recommended-latest (2026-10-22): in plugin 7.1.1 the two
// differ by one rule, the experimental `void-use-memo`, and the Oct 22
// verification pass advises staying off experimental compiler rules.
// `jsx-a11y` catches the accessibility mistakes a reviewer misses. The
// restricted imports are the kit's: one overlay system (Base UI), React
// Router 8 (no react-router-dom), and the browser never talks to Notion.
//
// ESLint 10 (2026-11-05): jsx-a11y 6.10.2, the newest, still declares eslint
// up to 9 as its peer, so package.json's `overrides` lets it share our eslint.
// Its rules run unchanged on 10: a probe with a bare <img>, a clickable <div>
// and an `href="#"` link got alt-text, click-events-have-key-events,
// no-static-element-interactions and anchor-is-valid. Drop the override once
// jsx-a11y lists eslint 10.
import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import jsxA11y from 'eslint-plugin-jsx-a11y';

export default [
  { ignores: ['dist/**', 'node_modules/**', 'public/sw.js', 'coverage/**', 'test-results/**', 'playwright-report/**'] },
  js.configs.recommended,
  reactHooks.configs.flat.recommended,
  jsxA11y.flatConfigs.recommended,
  {
    files: ['**/*.{js,jsx}'],
    languageOptions: {
      ecmaVersion: 'latest',
      sourceType: 'module',
      globals: { ...globals.browser, __BUILD_ID__: 'readonly' },
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
    rules: {
      // JSX identifiers count as used (no eslint-plugin-react here).
      'no-unused-vars': ['error', { varsIgnorePattern: '^[A-Z_]', argsIgnorePattern: '^_', caughtErrors: 'none', ignoreRestSiblings: true }],
      // Data loading with setState in an effect is the pattern phase 2.4
      // replaces with TanStack Query; reported, not blocking, until then.
      // Likewise a component the Compiler skips keeps its hand memoization.
      'react-hooks/set-state-in-effect': 'warn',
      'react-hooks/preserve-manual-memoization': 'warn',
      'no-restricted-imports': ['error', {
        paths: [
          { name: 'react-router-dom', message: 'React Router 8: import from "react-router".' },
          { name: 'cmdk', message: 'One overlay system: Base UI (@base-ui/react).' },
          { name: 'vaul', message: 'One overlay system: Base UI Drawer.' },
          { name: '@notionhq/client', message: 'The browser never calls Notion; go through the app API.' },
        ],
        patterns: [{ group: ['@radix-ui/*'], message: 'One overlay system: Base UI (@base-ui/react).' }],
      }],
      // Phase 2 exit: no Notion calls from the browser. The import is refused
      // above; this refuses the API's address written out by hand.
      'no-restricted-syntax': ['error',
        { selector: 'Literal[value=/api\\.notion\\.com/]', message: 'The browser never calls Notion; go through the app API.' },
        { selector: 'TemplateElement[value.raw=/api\\.notion\\.com/]', message: 'The browser never calls Notion; go through the app API.' },
      ],
    },
  },
  {
    files: ['**/*.test.{js,jsx}', 'src/test-setup.js', '*.config.js', 'scripts/**'],
    languageOptions: { globals: { ...globals.browser, ...globals.node, ...globals.vitest } },
  },
];
