// Einsatz-Diktat (Server) – Offline-Cache nur für die eigenen App-Dateien. Bei Änderungen VERSION erhöhen.
const VERSION = "s6";
const DATEIEN = ["./", "index.html", "app.js", "app.css", "manifest.json", "icon-180.png", "icon-512.png", "logo.svg", "anleitung.html", "anleitung.js"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(DATEIEN)));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k)))));
  self.clients.claim();
});

// Netz zuerst (damit Updates ankommen), sonst Cache. API-Aufrufe werden nie gecacht.
self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET") return;
  const url = new URL(e.request.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        if (r.ok) { const kopie = r.clone(); caches.open(VERSION).then((c) => c.put(e.request, kopie)); }
        return r;
      })
      .catch(() => caches.match(e.request, { ignoreSearch: true }).then((r) => r || caches.match("index.html")))
  );
});
