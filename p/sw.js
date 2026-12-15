/* Biruni phone page: kept on the phone, so it opens in the field without internet (the network first, this
   copy when there is none). Only the page and its own files are kept; every release has its own cache, and the
   older ones are dropped when the new worker takes over. */
const C='biruni-p-6a9c47fc1e3d';
const BASE=new URL('./',self.location.href).pathname;
const OK=['','index.html','scan.js','zxing_reader.wasm','manifest.webmanifest','icon.png','icon-512.png'].map(n=>BASE+n);
if(BASE.length>1)OK.push(BASE.slice(0,-1));
self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(
 caches.keys().then(ks=>Promise.all(ks.filter(k=>k.startsWith('biruni-p-')&&k!==C).map(k=>caches.delete(k))))
  .then(()=>self.clients.claim())));
self.addEventListener('fetch',e=>{const r=e.request;if(r.method!=='GET')return;
 const u=new URL(r.url);if(u.origin!==location.origin||OK.indexOf(u.pathname)<0)return;   /* the Drive return page etc.: never kept */
 const nav=r.mode==='navigate';
 e.respondWith(fetch(r).then(res=>{if(res.ok&&res.type==='basic'){const c=res.clone();caches.open(C).then(x=>x.put(r,c))}return res})
  .catch(()=>caches.match(r,{ignoreSearch:nav})))});
