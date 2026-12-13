// Service worker de l'application : garde seulement la coquille (pages, scripts, icônes)
// pour qu'elle s'ouvre même avec un réseau faible. Ne garde JAMAIS une réponse de l'API,
// ni le dossier, ni une photo : rien de personnel ne reste sur le téléphone.
const CACHE = "dalila-coquille-v1";

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(["/appli/"])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((cles) => Promise.all(cles.filter((c) => c !== CACHE).map((c) => caches.delete(c))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (/^\/(api|ws|health)/.test(url.pathname)) return; // toujours le réseau, jamais le cache
  // Réseau d'abord (version à jour), cache si hors ligne.
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        if (r.ok && (url.pathname.startsWith("/appli/") || url.pathname.startsWith("/assets/"))) {
          const copie = r.clone();
          void caches.open(CACHE).then((c) => c.put(e.request, copie));
        }
        return r;
      })
      .catch(() => caches.match(e.request).then((r) => r ?? caches.match("/appli/"))),
  );
});
