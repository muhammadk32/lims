/* ==========================================================
   LabMS Service Worker — PWA shell
   ----------------------------------------------------------
   Strategy:
   - Same-origin /static/ assets (css, js, images, uploads):
     cache-first, populated at runtime. Safe because these files
     are versioned by deploy, not per-user.
   - Page navigations: network-first. If the network is down we
     show a small offline notice instead of stale patient data —
     a LIMS should never display outdated results silently.
   - Everything else (POSTs, API calls, CDN): pass through.
   ========================================================== */

const STATIC_CACHE = 'labms-static-v4';

const OFFLINE_HTML = `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Offline — LabMS</title>
<style>
  body { font-family: system-ui, sans-serif; display: flex; min-height: 100vh;
         align-items: center; justify-content: center; margin: 0;
         background: #f8f9fa; color: #212529; }
  .card { text-align: center; padding: 32px; max-width: 340px; }
  h1 { font-size: 1.2rem; margin-bottom: 8px; }
  p { color: #6c757d; font-size: 0.9rem; }
</style></head>
<body><div class="card">
  <h1>You are offline</h1>
  <p>LabMS needs a connection to show live patient and result data.
     Reconnect and try again.</p>
</div></body></html>`;

self.addEventListener('install', function () {
  self.skipWaiting();
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys()
      .then(function (keys) {
        return Promise.all(
          keys.filter(function (k) { return k !== STATIC_CACHE; })
              .map(function (k) { return caches.delete(k); })
        );
      })
      .then(function () { return self.clients.claim(); })
  );
});

function isStaticAsset(url) {
  return url.pathname.indexOf('/static/') === 0;
}

/* ---------- Web Push ---------- */
self.addEventListener('push', function (event) {
  var data = { title: 'LabMS', body: '', url: '/' };
  try {
    if (event.data) {
      var parsed = event.data.json();
      if (parsed && typeof parsed === 'object') {
        data.title = parsed.title || data.title;
        data.body = parsed.body || '';
        data.url = parsed.url || data.url;
      } else {
        data.body = event.data.text();
      }
    }
  } catch (e) { /* keep defaults */ }

  event.waitUntil(
    self.registration.showNotification(data.title, {
      body: data.body,
      icon: '/static/images/icon-192.png',
      badge: '/static/images/icon-192.png',
      tag: 'labms-notification',
      renotify: true,
      vibrate: [300, 100, 300, 100, 300],
      requireInteraction: true,
      data: { url: data.url },
    })
  );
});

self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  var target = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      .then(function (clients) {
        for (var i = 0; i < clients.length; i++) {
          var c = clients[i];
          if (c.url.indexOf(self.location.origin) === 0 && 'focus' in c) {
            c.navigate(target);
            return c.focus();
          }
        }
        return self.clients.openWindow(target);
      })
  );
});

self.addEventListener('fetch', function (event) {
  const req = event.request;
  if (req.method !== 'GET') return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Page navigations: network first, offline notice as fallback.
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req).catch(function () {
        return new Response(OFFLINE_HTML, {
          headers: { 'Content-Type': 'text/html; charset=utf-8' },
        });
      })
    );
    return;
  }

  // Static assets: cache first, populate cache on miss.
  if (isStaticAsset(url)) {
    event.respondWith(
      caches.match(req).then(function (hit) {
        if (hit) return hit;
        return fetch(req).then(function (res) {
          if (res && res.ok) {
            const clone = res.clone();
            caches.open(STATIC_CACHE).then(function (cache) {
              cache.put(req, clone);
            });
          }
          return res;
        });
      })
    );
  }
});
