// Lets a published dashboard open with no internet after its first opening: the page's own files are kept on this device
// (the dashboard itself is kept by boot.js, encrypted). Only files of this site are touched; the network always wins when it
// answers, so a new page is never held back by an old copy.
const NAME = 'biruni-dash-shell-1';
const SHELL = ['./', 'index.html', 'page.js', 'page.css', 'gate.css', 'boot.js', 'engine.js', 'texts.json', '../lib/bpack.mjs', '../logo.svg'];

self.addEventListener('install', e => {
  e.waitUntil((async () => {
    const cache = await caches.open(NAME);
    await Promise.all(SHELL.map(async u => { try { const r = await fetch(new Request(u, {cache: 'reload'})); if (r.ok) await cache.put(new Request(u), r); } catch { /* offline: kept the next time */ } }));
    await self.skipWaiting();
  })());
});
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== NAME) await caches.delete(k);
  await self.clients.claim();
})()));
self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET' || u.origin !== location.origin || u.pathname.endsWith('/config.json') || r.headers.has('range')) return;
  e.respondWith((async () => {
    const cache = await caches.open(NAME);
    try {
      const res = await fetch(r);
      if (res.ok && res.type === 'basic') cache.put(r, res.clone()).catch(() => {});
      return res;
    } catch {
      return (await cache.match(r)) || (await cache.match(r, {ignoreSearch: true})) || Response.error();
    }
  })());
});
