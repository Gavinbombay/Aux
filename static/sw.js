/* AUX v2.38 Service Worker (always bypasses /api/ and /healthz) */
const CACHE_NAME = "aux-studio-v1";
const STATIC_ASSETS = [
  "./",
  "./index.html",
  "./styles.css?v=67",
  "./fonts.css?v=67",
  "./presence.js?v=67",
  "./app.js?v=67",
  "./aux-studio.js?v=67",
  "./aux-youtube.js?v=67",
  "./aux-clips.js?v=67b",
  "./aux-world.js?v=67",
  "./looplet.svg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname === "/healthz") return;

  event.respondWith(
    fetch(req)
      .then((resp) => {
        if (resp && resp.ok && resp.type === "basic") {
          const clone = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone)).catch(() => {});
        }
        return resp;
      })
      .catch(() => caches.match(req))
  );
});
