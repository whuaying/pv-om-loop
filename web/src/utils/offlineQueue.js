/**
 * 离线待办队列：断网时把写操作暂存本机，联网后按顺序补发。
 * 存储键与旧版原生前端共用，两套界面可互相补发。
 */
import { roleDemo } from './auth'
const LEGACY_KEY = roleDemo ? 'pvom-role-legacy-' + roleDemo.run : 'pvom-pending-v3'
const SCOPE_KEY = roleDemo ? 'pvom-role-scope-' + roleDemo.run : 'pvom-offline-scope-v1'
let identityProvider = () => ({ username: 'anonymous', siteId: 'KQ-SIM' })

export function setQueueIdentityProvider(provider) {
  if (typeof provider === 'function') identityProvider = provider
}

function scope() {
  try {
    const identity = identityProvider() || {}
    return `${identity.siteId || 'KQ-SIM'}:${identity.username || identity.id || 'anonymous'}`
  } catch { return 'KQ-SIM:anonymous' }
}

function storageKey() { return `pvom-pending-v4:${encodeURIComponent(scope())}` }

function scopedItems() {
  const current = scope()
  const target = storageKey()
  if (!localStorage.getItem(target) && localStorage.getItem(LEGACY_KEY)) {
    const legacy = JSON.parse(localStorage.getItem(LEGACY_KEY) || '[]')
    const old = (Array.isArray(legacy) ? legacy : []).map((item,index)=>({...item,scope:current,operationId:item.operationId||`legacy-${Date.now()}-${index}`}))
    localStorage.setItem(storageKey(),JSON.stringify(old))
    localStorage.removeItem(LEGACY_KEY)
  }
  localStorage.setItem(SCOPE_KEY, current)
  const items=queueItems().map((item, index) => ({
    ...item,
    operationId: item.operationId || `offline-${Date.now()}-${index}-${Math.random().toString(36).slice(2, 8)}`,
    scope: item.scope || current,
    expectedVersion: item.expectedVersion ?? item.body?.expectedVersion ?? null,
    queuedAt: item.queuedAt || new Date().toISOString(),
    status: item.status || 'pending'
  }))
  localStorage.setItem(target,JSON.stringify(items))
  return items
}

export function queueItems() {
  try {
    let raw=localStorage.getItem(storageKey())
    if(raw==null && localStorage.getItem(LEGACY_KEY)) {
      raw=localStorage.getItem(LEGACY_KEY)
      localStorage.setItem(storageKey(),raw)
      localStorage.removeItem(LEGACY_KEY)
    }
    const items = JSON.parse(raw || '[]')
    return Array.isArray(items) ? items : []
  } catch {
    return []
  }
}

export function queueLength() {
  return queueItems().length
}

export function hasQueued(path, body) {
  return queueItems().some(x => x.path === path && (!body || x.body?.id === body.id))
}

export function stash(path, body) {
  const items = scopedItems()
  const operationId = body?.operationId || `offline-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
  if (items.some(x => x.operationId === operationId)) return operationId
  items.push({ path, body: { ...body, operationId }, operationId, scope: scope(), expectedVersion: body?.expectedVersion ?? null, queuedAt: new Date().toISOString(), status: 'pending' })
  localStorage.setItem(storageKey(), JSON.stringify(items))
  localStorage.setItem(SCOPE_KEY, scope())
  return operationId
}

export function dropFirst() {
  const items = queueItems()
  localStorage.setItem(storageKey(), JSON.stringify(items.slice(1)))
}

export function clear() {
  localStorage.removeItem(storageKey())
}

function save(items) {
  localStorage.setItem(storageKey(), JSON.stringify(items))
}

/**
 * 顺序补发队列。send(path, body) 失败时保留队列并抛出异常。
 */
export async function flush(send) {
  let synced = 0
  while (queueLength()) {
    const items = scopedItems()
    const item = items[0]
    if (!item || item.scope !== scope()) throw new Error('離线队列所属用户或站点已变化，請切回原帳號同步')
    try {
      await send(item.path, { ...item.body, operationId: item.operationId, expectedVersion: item.expectedVersion })
    } catch (error) {
      const latest = scopedItems()
      if (error?.response?.status === 409 || /版本|冲突|已变化/.test(error?.message || '')) {
        latest[0] = { ...latest[0], status: 'conflict', conflict: error.message }
        save(latest)
      }
      throw error
    }
    save(queueItems().slice(1))
    synced++
  }
  return synced
}
