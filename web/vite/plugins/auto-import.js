import autoImport from 'unplugin-auto-import/vite'

// Vue / Vue Router / Pinia 的组合式 API 在 SFC 中免 import 直接使用
export default function createAutoImport() {
  return autoImport({
    imports: ['vue', 'vue-router', 'pinia'],
    dts: false
  })
}
