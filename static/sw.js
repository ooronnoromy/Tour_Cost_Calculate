/* Caches design assets only. Pages hold private money data, so they are never stored. */
const CACHE = 'tourcost-v1';
const ASSETS = ['/static/offline.html', '/static/icons/mark.svg'];

self.addEventListener('install', (event) => {
    event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
    event.waitUntil(caches.keys()
        .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
        .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (event) => {
    const { request } = event;
    if (request.method !== 'GET') return;
    if (request.mode === 'navigate') {
        event.respondWith(fetch(request).catch(() => caches.match('/static/offline.html')));
        return;
    }
    const url = new URL(request.url);
    if (url.origin !== location.origin || !url.pathname.startsWith('/static/')) return;
    // Network first, so an updated stylesheet is never hidden by an old copy.
    event.respondWith(fetch(request).then((response) => {
        if (response.ok) {
            const copy = response.clone();
            event.waitUntil(caches.open(CACHE).then((cache) => cache.put(request, copy)));
        }
        return response;
    }).catch(() => caches.match(request).then((hit) => hit || Response.error())));
});
