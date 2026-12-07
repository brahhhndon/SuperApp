import { defineConfig } from 'vite';
import babel from '@rolldown/plugin-babel';
import react, { reactCompilerPreset } from '@vitejs/plugin-react';
import { fileURLToPath, URL } from 'node:url';
import postcssGlobalData from '@csstools/postcss-global-data';
import postcssCustomMedia from 'postcss-custom-media';
import { demoApi } from './demo/plugin.js';
import { sectionPreload } from './build/section-preload.js';

// One app, three sections. In production the build is served as static files by
// the same FastAPI process that serves the API, so everything is same-origin
// and needs no proxy. In dev, Vite serves the UI and forwards API paths to
// whichever backend is running — three of them today, one after Phase 4.
// Where the merged app is listening. Overridable because the container
// publishes it on whatever HOST_PORT is free, and 8080 was already taken once.
const API_TARGET = process.env.VITE_API_TARGET || 'http://127.0.0.1:8080';

// The demo copy (phase 1.7): recorded, fictional API responses served by Vite
// itself, for screenshots, Lighthouse and the portfolio demo. Never in the
// deployed build. See web/demo/plugin.js and scripts/demo-seed.py.
const DEMO = process.env.SUPERAPP_SEED === 'demo';

// Names this build. The copy of the app's data kept on each device
// (src/shared/data/client.js) is thrown away when it changes, so a deploy
// that changes a response's shape never meets data saved in the old one.
const BUILD_ID = process.env.BUILD_ID || new Date().toISOString();

export default defineConfig({
  define: { __BUILD_ID__: JSON.stringify(BUILD_ID) },
  // React Compiler 1.0 memoizes components and hooks at build time, so the
  // hand-written useMemo/useCallback stops being the thing that keeps a list
  // of 900 places from re-rendering on every keystroke. It runs through Babel
  // after the React plugin, as @vitejs/plugin-react 6 documents.
  plugins: [
    react(),
    babel({ presets: [reactCompilerPreset()] }),
    sectionPreload(),
    ...(DEMO ? [demoApi()] : []),
  ],
  // The four size classes (src/shared/media.css) as custom media. global-data
  // feeds that one file to every stylesheet so each can write
  // `@media (--large)` without importing it; custom-media then expands the
  // names to plain range queries. Lightning CSS could do the second half but
  // is still experimental as Vite's CSS transformer.
  css: {
    postcss: {
      plugins: [
        postcssGlobalData({ files: [fileURLToPath(new URL('./src/shared/media.css', import.meta.url))] }),
        postcssCustomMedia(),
      ],
    },
  },
  resolve: {
    alias: {
      // kitchen's client imports validate.js and matcher.js directly. They stay
      // in apps/kitchen/lib rather than being copied here, because the Python
      // parity suite compares against that exact file — two copies would drift,
      // and the drift would be invisible until a recipe validated differently
      // in the browser than on the server.
      '@kitchen-lib': fileURLToPath(new URL('../apps/kitchen/lib', import.meta.url)),
    },
  },
  server: {
    fs: {
      // The alias above points outside the project root.
      allow: ['..'],
    },
    port: 5173,
    // One target. Each section used to run on its own port and these lines
    // rewrote the section prefix away — 5055, 3000 and 5050 — which stopped
    // working the moment those deployments were deleted, since nothing listens
    // there any more and `npm run dev` had no backend at all.
    //
    // The merged app serves the prefixes directly, so there is nothing to
    // rewrite: /api/city/events is the real path now, not a translation of one.
    //
    //     .venv/bin/uvicorn server.main:app --port 8080
    // In the demo copy the plugin answers /api itself, so nothing is proxied.
    proxy: DEMO ? {} : {
      '/api': API_TARGET,
      '/auth': API_TARGET,
      '/healthz': API_TARGET,
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    rolldownOptions: {
      output: {
        // The shell in one file. Rolldown's own splitting gave every module
        // the shell shares with a lazy screen a file of its own: five before
        // first paint where there had been two (react, jsx-runtime,
        // compiler-runtime, React Router's hooks, api.js). Over the preview
        // server's HTTP/1.1 they queue on six connections, and Lighthouse put
        // every route's first paint 150 ms later. build/section-preload.js
        // records the same effect from early API requests.
        //
        // Tried and taken out (2026-10-28): a group per section, to keep
        // Trip's place-sheet split from costing it a second file. Rolldown
        // answered with a facade file in front of each section, in series,
        // and an import cycle in the Recipe Box.
        codeSplitting: {
          groups: [
            // Everything the entry imports, directly or not ($initial is
            // Rolldown's own tag for it), and Rolldown's runtime.
            { name: 'core', tags: ['$initial'], priority: 1 },
            { name: 'core', test: /rolldown[\\/]runtime/, priority: 1 },
          ],
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './src/test-setup.js',
    // Room for the 5-second async waits in test-setup.js on a busy machine.
    testTimeout: 20000,
    // Playwright's specs (e2e/) run in real browsers through `npm run shots`.
    // *.late.test.jsx run only in the late-effects run (vitest.late.config.js).
    exclude: ['**/node_modules/**', 'e2e/**', 'dist/**', 'dist-demo/**', '**/*.late.test.jsx'],
    css: true,
  },
});
