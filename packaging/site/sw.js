// Хранит файлы сайта в браузере, чтобы он открывался без интернета. Данные пользователя сюда не попадают.
const NAME = 'objectmap-__VERSION__'
const FILES = __FILES__

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(NAME).then((cache) => cache.addAll(FILES)).then(() => self.skipWaiting()))
})
self.addEventListener('activate', (event) => {
  const old = (names) => names.filter((n) => n.startsWith('objectmap-') && n !== NAME)
  event.waitUntil(caches.keys().then((names) => Promise.all(old(names).map((n) => caches.delete(n)))).then(() => self.clients.claim()))
})
self.addEventListener('fetch', (event) => {
  const { request } = event
  if (request.method !== 'GET' || !request.url.startsWith(self.registration.scope)) return
  // Страница сначала из сети, чтобы новая версия сайта появлялась сразу; у остальных файлов имя меняется вместе с содержимым.
  if (request.mode === 'navigate') event.respondWith(fetch(request).catch(() => caches.match('./')))
  else event.respondWith(caches.match(request).then((found) => found ?? fetch(request)))
})
