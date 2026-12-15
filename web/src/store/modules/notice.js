import { listNotices } from '@/api/system'
import { errorMessage } from '@/utils/request'

const READ_KEY = 'pvom-notice-read'
const STALE_MS = 60000

function readReadMap() {
  try {
    return JSON.parse(localStorage.getItem(READ_KEY) || '{}')
  } catch {
    return {}
  }
}

/** 通知公告：顶栏铃铛与工作台共用一份列表，已读状态保存在本机 */
const useNoticeStore = defineStore('notice', {
  state: () => ({
    items: [],
    loadedAt: 0,
    loading: false,
    readMap: readReadMap()
  }),
  getters: {
    unreadCount: (s) => s.items.filter(n => !s.readMap[n.id]).length,
    latest: (s) => s.items.slice(0, 5),
    isUnread: (s) => (notice) => !s.readMap[notice.id]
  },
  actions: {
    async load(force = false) {
      if (this.loading || (!force && Date.now() - this.loadedAt < STALE_MS)) return
      this.loading = true
      try {
        const res = await listNotices()
        this.items = Array.isArray(res.data) ? res.data : []
        this.loadedAt = Date.now()
      } catch (err) {
        // 通知加载失败不打断主流程
        console.warn('通知加载失败：', errorMessage(err))
      } finally {
        this.loading = false
      }
    },
    markRead(ids) {
      ids.forEach(id => { this.readMap[id] = true })
      localStorage.setItem(READ_KEY, JSON.stringify(this.readMap))
    },
    markAllRead() {
      this.markRead(this.items.map(n => n.id))
    }
  }
})

export default useNoticeStore
