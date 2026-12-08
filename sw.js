// Einsatz-Diktat – Offline-Cache. Bei Änderungen VERSION erhöhen.
const VERSION = "v12";
const DATEIEN = ["./", "index.html", "manifest.json", "whisper-worker.js", "icon-180.png", "icon-512.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(DATEIEN)));
  self.skipWaiting();
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

// Netz zuerst (damit Updates ankommen), sonst Cache
self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET") return;
  // Nur eigene Dateien cachen. Modell- und Bibliotheksdateien (CDN, Hugging Face)
  // verwaltet die Whisper-Bibliothek selbst im Browser-Cache.
  if (new URL(e.request.url).origin !== self.location.origin) return;
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        const kopie = r.clone();
        caches.open(VERSION).then((c) => c.put(e.request, kopie));
        return r;
      })
      .catch(() => caches.match(e.request).then((r) => r || caches.match("index.html")))
  );
});
