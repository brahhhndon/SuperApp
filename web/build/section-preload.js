/**
 * Preload the section the app is opening on, before the entry bundle runs.
 *
 * Each section is a lazy chunk (App.jsx), so on a cold open the browser
 * learns it needs `/assets/dining-*.js` only after the entry has downloaded,
 * parsed and rendered the router: one more round trip, in series, before any
 * content. Lighthouse's mobile run put Date Night's first content past 2 s.
 *
 * At build time this reads the bundle, finds each section's chunk with the
 * CSS and shared chunks it imports, and writes a tiny inline script into
 * index.html that adds `modulepreload` (and style preload) links for the
 * section named by the URL. The section then downloads alongside the entry
 * instead of after it. Dev is untouched: there are no chunks to name.
 *
 * Tried and taken out (2026-10-22): also starting the section's first API
 * requests here. Lighthouse's mobile run got 0.3 s *slower* (2.42 to 2.71 s
 * LCP on Date Night) because the local preview server speaks HTTP/1.1, where
 * five early requests queue the code behind them on six connections. Behind
 * Cloudflare (HTTP/2) that cost would not exist, but it is unmeasured here;
 * phase 2's cached data makes the question moot.
 *
 * Back, as one request (Nov 2): Date Night's five are one answer now
 * (/api/dining/first-screen), which takes one connection, started after the
 * code's preloads. The answer waits on `window.__superappEarly` for the first
 * `apiFetch` of its URL (shared/api.js `takeEarly`). Lighthouse, same Mac and
 * day, Date Night's median LCP: 3.17 s before; 3.01 s with the demo's answers
 * compressed as the server's are (demo/plugin.js `encode`); 2.86 s with this
 * as well. Drawing the sync bar a frame before the rest was tried with it and
 * measured nothing (2.88 s without it), so it is not here.
 */
export const SECTION_PATHS = {
  dining: ['dining', ''],   // `/` redirects to the first section
  kitchen: ['kitchen'],
  city: ['city'],
  career: ['career'],
  trip: ['trip'],
  // Left out when Money arrived, so a cold open of /money waited on the entry
  // before asking for its code, the one section that did (review, 2026-11-20).
  money: ['money'],
};

/** The first screen's data, started with its code, by the URL's first segment.
    Only `dining` itself: `/` may open Home or wherever you were (App.jsx). */
export const EARLY_DATA = {
  dining: '/api/dining/first-screen',
};

/** { firstPathSegment: { js: [...], css: [...] } } from a Rollup/Rolldown bundle. */
export function sectionAssets(bundle, base = '/') {
  const chunks = Object.values(bundle).filter((c) => c.type === 'chunk');
  const byFile = Object.fromEntries(chunks.map((c) => [c.fileName, c]));
  const out = {};
  for (const [id, segments] of Object.entries(SECTION_PATHS)) {
    const chunk = chunks.find((c) => c.facadeModuleId
      && c.facadeModuleId.replace(/\\/g, '/').endsWith(`/sections/${id}/index.jsx`));
    if (!chunk) continue;
    const js = new Set();
    const css = new Set();
    const visit = (c) => {
      if (!c || js.has(c.fileName)) return;
      js.add(c.fileName);
      (c.viteMetadata?.importedCss || []).forEach((f) => css.add(f));
      (c.imports || []).forEach((f) => { if (!byFile[f]?.isEntry) visit(byFile[f]); });
    };
    visit(chunk);
    const assets = { js: [...js].map((f) => base + f), css: [...css].map((f) => base + f) };
    segments.forEach((s) => { out[s] = assets; });
  }
  return out;
}

export function inlineScript(assets, data = EARLY_DATA) {
  return `(function(){try{var m=${JSON.stringify(assets)},D=${JSON.stringify(data)};`
    + "var seg=location.pathname.split('/')[1]||'',a=m[seg];if(!a)return;"
    + "a.js.forEach(function(h){var l=document.createElement('link');l.rel='modulepreload';l.href=h;document.head.appendChild(l);});"
    // crossOrigin '' as Vite's loader sets on the stylesheet it adds for the
    // chunk: without it the two differ in credentials mode, the preload is not
    // reused, and each stylesheet was fetched again before the section could
    // render (a round trip each over the preview server, Nov 2).
    + "a.css.forEach(function(h){var l=document.createElement('link');l.rel='preload';l.as='style';l.crossOrigin='';l.href=h;document.head.appendChild(l);});"
    // After the code's preloads, so on HTTP/1.1 it takes a connection the
    // code is not waiting for. Its failure is the screen's to report: caught
    // here only so an answer nobody takes is not an unhandled rejection.
    + "var u=D[seg];if(u){var p=fetch(u,{headers:{'X-Requested-With':'XMLHttpRequest'},credentials:'same-origin'});"
    + "p.catch(function(){});(window.__superappEarly=window.__superappEarly||{})[u]={at:performance.now(),response:p};}"
    + '}catch(e){}})();';
}

/**
 * Every file the build put under assets/, for the service worker (second
 * review, 2026-11-20). public/sw.js prunes the assets an old shell kept to
 * those the new shell names, and the shell named only the entry and the
 * sections: each deploy dropped every lazy chunk (Trip's Explore, TripMap and
 * PlaceSheet, Search, the map worker), changed or not, so a deploy on a weak
 * signal left them uncached until each was opened online again. Listed in a
 * meta tag, the whole build is named, and an unchanged chunk is kept.
 * Source maps are left out: the worker never caches them.
 */
export function buildAssets(bundle, base = '/') {
  return Object.values(bundle)
    .map((item) => item.fileName)
    .filter((name) => name && name.startsWith('assets/') && !name.endsWith('.map'))
    .sort()
    .map((name) => base + name);
}

export function sectionPreload() {
  return {
    name: 'superapp-section-preload',
    apply: 'build',
    transformIndexHtml: {
      order: 'post',
      handler(html, ctx) {
        if (!ctx.bundle) return html;
        const tags = [];
        const all = buildAssets(ctx.bundle);
        if (all.length) tags.push({ tag: 'meta', attrs: { name: 'superapp-assets', content: all.join(' ') }, injectTo: 'head' });
        const assets = sectionAssets(ctx.bundle);
        if (Object.keys(assets).length) tags.push({ tag: 'script', children: inlineScript(assets), injectTo: 'head' });
        return tags.length ? tags : html;
      },
    },
  };
}
