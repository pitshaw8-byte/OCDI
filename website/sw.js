/* Cache public offline UI only. Account pages, APIs and user data stay network-only. */
const CACHE = 'swanarshin-upload-brand-v1';
const OFFLINE = '/offline.html';
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll([OFFLINE, '/assets/swanarshin-upload-icon-192.png', '/assets/swanarshin-upload-icon-512.png'])).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith('ocdi-offline-') && key !== CACHE).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET' || new URL(event.request.url).origin !== self.location.origin) return;
  if (event.request.mode === 'navigate') {
    event.respondWith(fetch(event.request).catch(() => caches.match(OFFLINE)));
  }
});

/* Public-news push delivery. Each event keeps a stable notification tag. */
self.addEventListener('push', event => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) {}
  let url = '/';
  try { const target = new URL(data.url || '/', self.location.origin); if (target.origin === self.location.origin) url = target.pathname + target.search + target.hash; } catch (_) {}
  event.waitUntil(self.registration.showNotification(data.title || 'စွမ်းအားရှင် သတင်းအသစ်', {
    body: data.body || 'သတင်းအသစ်ကို ဖတ်ရှုရန် နှိပ်ပါ။',
    icon: '/assets/swanarshin-upload-icon-192.png', badge: '/assets/swanarshin-upload-icon-192.png',
    tag: 'ocdi-event-' + (data.id || data.event_key || 'news'),
    renotify: false, data: {url}, timestamp: Date.now()
  }));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || '/', self.location.origin);
  if (target.origin !== self.location.origin) return;
  event.waitUntil(clients.matchAll({type:'window',includeUncontrolled:true}).then(async windows => {
    const existing = windows.find(client => new URL(client.url).origin === target.origin);
    if (existing) { await existing.navigate(target.href); return existing.focus(); }
    return clients.openWindow(target.href);
  }));
});
