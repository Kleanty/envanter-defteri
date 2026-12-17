/* Envanter: tarama sayfasını ve dosyalarını çevrimdışı açılabilir tutar. Veri (katalog, kuyruk) IndexedDB'dedir. */
const SURUM = 'envanter-v1';
const ONBELLEK = ['/depo', '/static/app.css', '/static/depo.js', '/static/vendor/zxing_reader.js', '/static/vendor/zxing_reader.wasm', '/static/ikon-192.png', '/manifest.webmanifest'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(SURUM).then((c) => Promise.all(ONBELLEK.map((u) => fetch(u, { credentials: 'same-origin' }).then((r) => (r.ok && !r.redirected ? c.put(u, r) : null)).catch(() => null)))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((k) => Promise.all(k.filter((x) => x !== SURUM).map((x) => caches.delete(x)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET' || u.origin !== location.origin || u.pathname.startsWith('/api/')) return;      // API her zaman ağdan
  if (u.pathname === '/depo') {                       // sayfa: önce ağ, olmazsa önbellek (giriş sayfasına yönlenen yanıt saklanmaz)
    e.respondWith(fetch(r).then((res) => { if (res.ok && !res.redirected) { const k = res.clone(); caches.open(SURUM).then((c) => c.put('/depo', k)); } return res; })
      .catch(() => caches.match('/depo')));
    return;
  }
  if (u.pathname.startsWith('/static/') || u.pathname === '/manifest.webmanifest') {                      // dosyalar: önce önbellek, arkada tazele
    e.respondWith(caches.match(r).then((hit) => {
      const ag = fetch(r).then((res) => { if (res.ok) { const k = res.clone(); caches.open(SURUM).then((c) => c.put(r, k)); } return res; }).catch(() => hit);
      return hit || ag;
    }));
  }
});
