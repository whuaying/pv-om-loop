/** 浏览器端文件下载（Blob），不依赖 file-saver */

export function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function downloadFile(content, filename, type = 'text/plain;charset=utf-8') {
  saveBlob(content instanceof Blob ? content : new Blob([content], { type }), filename)
}

export function downloadText(text, filename, { type = 'text/plain;charset=utf-8', bom = '' } = {}) {
  downloadFile(bom + text, filename, type)
}

/** CSV 导出：带 BOM 便于 Excel 直接识别中文 */
export function downloadCsv(rows, filename) {
  const csv = rows.map(row => row.map(v => `"${String(v ?? '').replace(/"/g, '""')}"`).join(',')).join('\r\n')
  downloadText(csv, filename, { type: 'text/csv;charset=utf-8', bom: '\ufeff' })
}

export function downloadJson(data, filename) {
  downloadFile(JSON.stringify(data, null, 2), filename, 'application/json;charset=utf-8')
}
