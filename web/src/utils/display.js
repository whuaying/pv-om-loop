/**
 * 显示模式：标准 / 大字 / 路演。夜间由 settings store 的暗色主题负责，
 * 但与旧版原生前端共用 pvom-display 存储键（旧版用 night 表示夜间）。
 */
const KEY = 'pvom-display'

export const DISPLAY_MODES = [
  { value: 'standard', label: '标准' },
  { value: 'large', label: '大字' },
  { value: 'show', label: '路演' }
]

export function readDisplay() {
  const value = localStorage.getItem(KEY)
  return DISPLAY_MODES.some(m => m.value === value) ? value : 'standard'
}

export function writeDisplay(mode) {
  const dark = document.documentElement.classList.contains('dark')
  localStorage.setItem(KEY, dark ? 'night' : mode)
}

/** 旧版把夜间模式记在 pvom-display 里，首次进入新界面时沿用 */
export function adoptLegacyNight() {
  const schemeKey = 'vueuse-color-scheme'
  if (localStorage.getItem(schemeKey) == null && localStorage.getItem(KEY) === 'night') {
    localStorage.setItem(schemeKey, 'dark')
  }
}

export function applyDisplay(mode) {
  document.documentElement.dataset.display = mode
}
