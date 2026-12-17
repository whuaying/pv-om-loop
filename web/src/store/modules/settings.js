import defaultSettings from '@/settings'
import { useDark, useToggle } from '@vueuse/core'
import { useDynamicTitle } from '@/utils/dynamicTitle'
import { handleThemeStyle } from '@/utils/theme'
import { adoptLegacyNight, writeDisplay } from '@/utils/display'

// 默认亮色主题：首次访问（无本地偏好）时不跟随系统深色
const DARK_SCHEME_KEY = 'vueuse-color-scheme'
adoptLegacyNight()
if (localStorage.getItem(DARK_SCHEME_KEY) == null && window.matchMedia('(prefers-color-scheme: dark)').matches) {
  localStorage.setItem(DARK_SCHEME_KEY, 'light')
}
const isDark = useDark()
const toggleDark = useToggle(isDark)

const { sideTheme, showSettings, navType, tagsView, tagsViewPersist, tagsIcon, tagsViewStyle, fixedHeader, sidebarLogo, dynamicTitle, footerVisible, footerContent } = defaultSettings

const storageSetting = JSON.parse(localStorage.getItem('layout-setting') || 'null') || {}

const useSettingsStore = defineStore('settings', {
  state: () => ({
    title: '',
    theme: storageSetting.theme || '#087e77',
    sideTheme: storageSetting.sideTheme || sideTheme,
    showSettings: showSettings,
    navType: storageSetting.navType === undefined ? navType : storageSetting.navType,
    tagsView: storageSetting.tagsView === undefined ? tagsView : storageSetting.tagsView,
    tagsViewPersist: storageSetting.tagsViewPersist === undefined ? tagsViewPersist : storageSetting.tagsViewPersist,
    tagsIcon: storageSetting.tagsIcon === undefined ? tagsIcon : storageSetting.tagsIcon,
    tagsViewStyle: storageSetting.tagsViewStyle === undefined ? tagsViewStyle : storageSetting.tagsViewStyle,
    fixedHeader: storageSetting.fixedHeader === undefined ? fixedHeader : storageSetting.fixedHeader,
    sidebarLogo: storageSetting.sidebarLogo === undefined ? sidebarLogo : storageSetting.sidebarLogo,
    dynamicTitle: storageSetting.dynamicTitle === undefined ? dynamicTitle : storageSetting.dynamicTitle,
    footerVisible: storageSetting.footerVisible === undefined ? footerVisible : storageSetting.footerVisible,
    footerContent: footerContent,
    isDark: isDark.value
  }),
  actions: {
    // 修改布局设置
    changeSetting(data) {
      const { key, value } = data
      if (Object.prototype.hasOwnProperty.call(this, key)) {
        this[key] = value
      }
    },
    // 设置网页标题
    setTitle(title) {
      this.title = title
      useDynamicTitle()
    },
    // 切换暗黑模式，并同步旧版界面的夜间偏好
    toggleTheme() {
      this.isDark = !this.isDark
      toggleDark()
      nextTick(() => {
        handleThemeStyle(this.theme)
        writeDisplay(document.documentElement.dataset.display || 'standard')
      })
    }
  }
})

export default useSettingsStore
