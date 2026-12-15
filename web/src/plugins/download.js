import { saveBlob } from '@/utils/download'

/** 下载服务端文件（按 URL 拉取后保存为文件） */
export default {
  async name(url, saveName) {
    const res = await fetch(url)
    if (!res.ok) throw new Error(`下载失败（HTTP ${res.status}）`)
    saveBlob(await res.blob(), saveName || url.split('/').pop())
  },
  async resource(resourceUrl) {
    const res = await fetch(import.meta.env.VITE_APP_BASE_API + resourceUrl)
    if (!res.ok) throw new Error(`下载失败（HTTP ${res.status}）`)
    const blob = await res.blob()
    saveBlob(blob, decodeURIComponent(res.headers.get('content-disposition')?.split('filename=')[1] || resourceUrl.split('/').pop()))
  },
  async zip(url, targetName) {
    const res = await fetch(url)
    if (!res.ok) throw new Error(`下载失败（HTTP ${res.status}）`)
    saveBlob(await res.blob(), targetName)
  }
}
