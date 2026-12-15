/**
 * 离线待办队列：断网时把写操作暂存本机，联网后按顺序补发。
 * 存储键与旧版原生前端共用，两套界面可互相补发。
 */
const KEY = 'pvom-pending-v3'

export function queueItems() {
  try {
    const items = JSON.parse(localStorage.getItem(KEY) || '[]')
    return Array.isArray(items) ? items : []
  } catch {
    return []
  }
}

export function queueLength() {
  return queueItems().length
}

export function hasQueued(path) {
  return queueItems().some(x => x.path === path)
}

export function stash(path, body) {
  const items = queueItems()
  items.push({ path, body })
  localStorage.setItem(KEY, JSON.stringify(items))
}

export function dropFirst() {
  const items = queueItems()
  localStorage.setItem(KEY, JSON.stringify(items.slice(1)))
}

export function clear() {
  localStorage.removeItem(KEY)
}

function save(items) {
  localStorage.setItem(KEY, JSON.stringify(items))
}

/**
 * 顺序补发队列。send(path, body) 失败时保留队列并抛出异常。
 */
export async function flush(send) {
  let synced = 0
  while (queueLength()) {
    const { path, body } = queueItems()[0]
    await send(path, body)
    save(queueItems().slice(1))
    synced++
  }
  return synced
}
