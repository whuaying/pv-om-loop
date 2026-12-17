// 新版前端离线外壳（与 backend/server.py 同源托管时生效，开发模式不注册）。
// 页面：网络优先，断网回退到最近一次缓存；带哈希的构建资源：缓存优先；接口（/api/）永不缓存。
const CACHE = 'pvom-web-v49-roles'
const SPA_ENTRY = '/'
const LEGACY_ENTRY = '/legacy/'

self.addEventListener('install', event => {
  // 预缓存入口页；失败不阻塞安装，运行时仍会补缓存
  event.waitUntil(
    caches.open(CACHE).then(cache => cache.addAll([SPA_ENTRY, LEGACY_ENTRY])).catch(() => {})
  )
  self.skipWaiting()
})

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      // 清理旧版前端的外壳缓存与历史版本缓存（同作用域下旧 Service Worker 已被本文件替换）
      .then(keys => Promise.all(keys.filter(key => key !== CACHE && key.startsWith('pvom-')).map(key => caches.delete(key))))
      .then(() => self.clients.claim())
  )
})

function save(request, response) {
  if (!response || response.status !== 200 || response.headers.get('Cache-Control')?.includes('no-store')) return
  const copy = response.clone()
  caches.open(CACHE).then(cache => cache.put(request, copy)).catch(() => {})
}

self.addEventListener('fetch', event => {
  const request = event.request
  if (request.method !== 'GET' || request.mode === 'only-if-cached') return
  const url = new URL(request.url)
  if (url.origin !== location.origin || url.pathname.startsWith('/api/')) return
  // 离线三维工作台入口体积大且独立于 SPA，不拦截、不写入外壳缓存，避免覆盖首页缓存
  if (url.pathname === '/sim' || url.pathname.startsWith('/sim/')) return

  // 页面导航：网络优先；断网时回退到入口页（旧版路径回退到旧版入口）
  if (request.mode === 'navigate') {
    const legacy = url.pathname.startsWith('/legacy')
    event.respondWith(
      fetch(request)
        .then(response => {
          save(legacy ? LEGACY_ENTRY : SPA_ENTRY, response)
          return response
        })
        .catch(() => caches.match(legacy ? LEGACY_ENTRY : SPA_ENTRY))
    )
    return
  }

  // 带哈希的构建资源不可变，缓存优先；其余静态文件网络优先并写入缓存
  event.respondWith(
    url.pathname.startsWith('/static/')
      ? caches.match(request).then(hit => hit || fetch(request).then(response => {
          save(request, response)
          return response
        }))
      : fetch(request)
          .then(response => {
            save(request, response)
            return response
          })
          .catch(() => caches.match(request))
  )
})
