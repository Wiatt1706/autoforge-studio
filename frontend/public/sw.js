// AutoForge Companion Service Worker — PWA installability & OS notification click focus
self.addEventListener('install', (event) => {
  self.skipWaiting()
})

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim())
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clients) => {
      for (const client of clients) {
        const url = new URL(client.url)
        if ('focus' in client && (url.pathname === '/mobile' || url.searchParams.get('client') === 'mobile')) {
          return client.focus()
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow('/mobile')
      }
    })
  )
})

self.addEventListener('push', (event) => {
  let payload = { title: 'Orlume 远程协助提醒', body: 'PC 端有新的截图反馈等待处理' }
  try {
    if (event.data) payload = Object.assign(payload, event.data.json())
  } catch {
    if (event.data) payload.body = event.data.text()
  }
  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      icon: '/icon.svg',
      badge: '/icon.svg',
      vibrate: [180, 80, 220],
      requireInteraction: true,
    })
  )
})
