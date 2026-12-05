// Ma semaine sport : réseau d'abord, et la dernière version gardée pour ouvrir l'appli sans réseau.
const CACHE = "ma-semaine-sport-v1";
const BASE = ["./", "index.html", "manifest.webmanifest", "icon-192.png", "icon-512.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(BASE)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin) return;   // ntfy, polices : pas touchés
  const cle = url.origin + url.pathname;                                 // sans le ?v=… anti-cache
  e.respondWith(
    fetch(req).then(rep => {
      if (rep.ok) { const copie = rep.clone(); caches.open(CACHE).then(c => c.put(cle, copie)); }
      return rep;
    }).catch(() => caches.match(cle).then(r => r || caches.match("index.html")))
  );
});
