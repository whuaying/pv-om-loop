<template>
  <div class="navbar">
    <hamburger id="hamburger-container" :is-active="appStore.sidebar.opened" class="hamburger-container" @toggleClick="toggleSideBar" />
    <breadcrumb id="breadcrumb-container" class="breadcrumb-container" />

    <!-- 自动巡演状态：运行中可暂停、跳过等待、终止 -->
    <div v-if="tour.running" class="tour-status" role="status">
      <span class="tour-dot"></span>
      <span class="tour-step" :title="tour.step">巡演中<template v-if="tour.step"> · {{ tour.step }}</template></span>
      <el-button link type="primary" size="small" @click="tour.togglePause()">{{ tour.paused ? '继续' : '暂停' }}</el-button>
      <el-button link size="small" @click="tour.requestSkip()">跳过等待</el-button>
      <el-button link size="small" @click="confirmStop">终止</el-button>
    </div>

    <!-- 连接状态：离线时显示快照时间，并可同步本机待办 -->
    <div class="conn-status" :class="{ 'is-offline': station.offline }">
      <span class="live-dot"></span>
      <span class="conn-text">{{ station.offline ? '离线' : '模拟运行' }}</span>
      <el-tooltip v-if="station.offline && station.lastSeen" :content="'快照时间 ' + station.lastSeen" placement="bottom">
        <span class="conn-seen">{{ station.lastSeen }}</span>
      </el-tooltip>
      <el-button v-if="pendingCount" link type="primary" size="small" @click="station.flushQueue()">同步待办 {{ pendingCount }}</el-button>
    </div>

    <div class="right-menu">
      <screenfull id="screenfull" class="right-menu-item hover-effect" />

      <el-tooltip content="显示模式：标准 / 大字 / 路演" effect="dark" placement="bottom">
        <el-dropdown trigger="click" class="right-menu-item hover-effect" @command="appStore.setDisplay">
          <div class="display-trigger">
            <svg-icon icon-class="size" />
            <span class="display-label">{{ displayLabel }}</span>
          </div>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item v-for="mode in DISPLAY_MODES" :key="mode.value" :command="mode.value" :disabled="appStore.display === mode.value">
                {{ mode.label }}
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </el-tooltip>

      <el-tooltip content="主题模式" effect="dark" placement="bottom">
        <div class="right-menu-item hover-effect theme-switch-wrapper" @click="toggleTheme">
          <svg-icon v-if="settingsStore.isDark" icon-class="sunny" />
          <svg-icon v-else icon-class="moon" />
        </div>
      </el-tooltip>

      <notice-bell id="header-notice" class="right-menu-item" />

      <el-dropdown trigger="hover" class="avatar-container right-menu-item" @command="handleCommand">
        <div class="avatar-wrapper">
          <img :src="userStore.avatar" class="user-avatar" alt="" />
          <span class="user-nickname">{{ userStore.name || userStore.username }}</span>
          <span v-if="userStore.roleName && userStore.roleName !== userStore.name" class="user-role">{{ userStore.roleName }}</span>
        </div>
        <template #dropdown>
          <el-dropdown-menu>
            <router-link to="/profile">
              <el-dropdown-item>个人中心</el-dropdown-item>
            </router-link>
            <el-dropdown-item v-if="settingsStore.showSettings" command="setLayout">
              <span>布局设置</span>
            </el-dropdown-item>
            <el-dropdown-item v-if="userStore.loginRequired" divided command="logout">
              <span>退出登录</span>
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>
  </div>
</template>

<script setup>
import { ElMessageBox } from 'element-plus'
import Breadcrumb from '@/components/Breadcrumb'
import Hamburger from '@/components/Hamburger'
import Screenfull from '@/components/Screenfull'
import NoticeBell from './NoticeBell'
import useAppStore from '@/store/modules/app'
import useUserStore from '@/store/modules/user'
import useSettingsStore from '@/store/modules/settings'
import useStationStore from '@/store/modules/station'
import useTourStore from '@/store/modules/tour'
import { DISPLAY_MODES } from '@/utils/display'
import { queueLength } from '@/utils/offlineQueue'

const appStore = useAppStore()
const userStore = useUserStore()
const settingsStore = useSettingsStore()
const station = useStationStore()
const tour = useTourStore()

const displayLabel = computed(() => DISPLAY_MODES.find(m => m.value === appStore.display)?.label || '标准')
// 离线待办条数：随状态刷新与队列变化更新
const pendingCount = computed(() => {
  station.offline
  station.loaded
  return queueLength()
})

function toggleSideBar() {
  appStore.toggleSideBar()
}

function handleCommand(command) {
  switch (command) {
    case 'setLayout':
      emits('setLayout')
      break
    case 'logout':
      logout()
      break
    default:
      break
  }
}

function logout() {
  ElMessageBox.confirm('确定注销并退出系统吗？', '提示', {
    confirmButtonText: '确定',
    cancelButtonText: '取消',
    type: 'warning'
  }).then(() => {
    tour.stop(true)
    userStore.logOut().then(() => {
      location.href = '/index'
    })
  }).catch(() => {})
}

function confirmStop() {
  ElMessageBox.confirm('终止当前自动巡演？后台已创建的任务会继续执行。', '提示', {
    confirmButtonText: '终止巡演',
    cancelButtonText: '继续巡演',
    type: 'warning'
  }).then(() => tour.stop()).catch(() => {})
}

const emits = defineEmits(['setLayout'])

async function toggleTheme(event) {
  const x = event?.clientX || window.innerWidth / 2
  const y = event?.clientY || window.innerHeight / 2
  const wasDark = settingsStore.isDark

  const isReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const isSupported = document.startViewTransition && !isReducedMotion && !document.hidden

  if (!isSupported) {
    settingsStore.toggleTheme()
    return
  }

  try {
    const transition = document.startViewTransition(async () => {
      await new Promise(resolve => setTimeout(resolve, 10))
      settingsStore.toggleTheme()
      await nextTick()
    })
    // 兜底：个别环境下 transition 回调不执行，确保主题最终被切换
    const watchdog = setTimeout(() => {
      if (settingsStore.isDark === wasDark) {
        settingsStore.toggleTheme()
      }
    }, 300)
    await transition.ready

    const endRadius = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y))
    const clipPath = [`circle(0px at ${x}px ${y}px)`, `circle(${endRadius}px at ${x}px ${y}px)`]
    document.documentElement.animate(
      {
        clipPath: !wasDark ? [...clipPath].reverse() : clipPath
      },
      {
        duration: 650,
        easing: 'cubic-bezier(0.4, 0, 0.2, 1)',
        fill: 'forwards',
        pseudoElement: !wasDark ? '::view-transition-old(root)' : '::view-transition-new(root)'
      }
    )
    await transition.finished
    clearTimeout(watchdog)
  } catch (error) {
    console.warn('View transition failed, falling back to immediate toggle:', error)
    if (settingsStore.isDark === wasDark) {
      settingsStore.toggleTheme()
    }
  }
}
</script>

<style lang="scss" scoped>
.navbar {
  height: 56px;
  overflow: hidden;
  position: relative;
  background: var(--header-bg);
  border-bottom: 1px solid var(--header-border);
  display: flex;
  align-items: center;
  box-sizing: border-box;
  padding: 0 var(--space-2, 8px);

  .hamburger-container {
    height: 36px;
    width: 36px;
    border-radius: var(--radius-md);
    cursor: pointer;
    transition: background-color var(--transition-fast) var(--ease-in-out);
    -webkit-tap-highlight-color: transparent;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    margin-right: 4px;

    &:hover {
      background: var(--bg-hover);
    }

    &:focus-visible {
      outline: 2px solid var(--color-primary);
      outline-offset: -2px;
    }
  }

  .breadcrumb-container {
    flex-shrink: 1;
    min-width: 0;
  }

  /* 巡演状态条 */
  .tour-status {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    flex-shrink: 0;
    margin-left: var(--space-3);
    padding: 0 var(--space-2);
    height: 30px;
    border-radius: var(--radius-full);
    background: var(--color-primary);
    color: #fff;
    font-size: var(--text-sm);
    max-width: 46vw;

    .tour-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: #fff;
      box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.25);
      animation: tour-pulse 1.4s ease-in-out infinite;
    }

    .tour-step {
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      font-weight: var(--weight-medium);
    }

    .el-button + .el-button {
      margin-left: 0;
    }

    :deep(.el-button) {
      color: #fff;

      &:hover {
        color: #fff;
        opacity: 0.8;
      }

      &.is-link {
        padding: 0 4px;
        height: 24px;
      }
    }
  }

  /* 连接状态 */
  .conn-status {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    margin-left: auto;
    margin-right: var(--space-2);
    font-size: var(--text-sm);
    color: var(--text-secondary);
    white-space: nowrap;
    flex-shrink: 0;

    .live-dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--color-success);
      box-shadow: 0 0 0 3px rgba(22, 163, 74, 0.16);
    }

    .conn-seen {
      max-width: 150px;
      overflow: hidden;
      text-overflow: ellipsis;
      cursor: default;
    }

    &.is-offline {
      color: var(--color-warning);

      .live-dot {
        background: var(--color-warning);
        box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.18);
        animation: tour-pulse 1.2s ease-in-out infinite;
      }
    }
  }

  .right-menu {
    height: 100%;
    display: flex;
    align-items: center;
    margin-left: var(--space-1);

    &:focus {
      outline: none;
    }

    .right-menu-item {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 0 8px;
      height: 56px;
      font-size: 17px;
      color: var(--text-regular);
      vertical-align: text-bottom;

      &.hover-effect {
        cursor: pointer;
        transition: background-color var(--transition-fast) var(--ease-in-out),
          color var(--transition-fast) var(--ease-in-out);

        &:hover {
          background: var(--bg-hover);
          color: var(--text-primary);
        }

        &:focus-visible {
          outline: 2px solid var(--color-primary);
          outline-offset: -2px;
          border-radius: var(--radius-md);
        }
      }

      .display-trigger {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        outline: none;

        .display-label {
          font-size: var(--text-sm);
          line-height: 1;
        }
      }

      &.theme-switch-wrapper {
        display: flex;
        align-items: center;

        svg {
          transition: transform var(--transition-base) var(--ease-in-out);

          &:hover {
            transform: rotate(15deg);
          }
        }
      }
    }

    .avatar-container {
      margin-right: 4px;
      padding-right: 0;
      height: 56px;

      .avatar-wrapper {
        display: flex;
        align-items: center;
        height: 100%;
        cursor: pointer;
        border-radius: var(--radius-md);
        padding: 0 8px;
        transition: background-color var(--transition-fast) var(--ease-in-out);

        &:hover {
          background: var(--bg-hover);
        }

        .user-avatar {
          cursor: pointer;
          width: 28px;
          height: 28px;
          margin-right: 8px;
          border-radius: 50%;
          outline: 2px solid var(--border-light);
        }

        .user-nickname {
          font-size: 14px;
          font-weight: var(--weight-medium);
          color: var(--text-primary);
          max-width: 120px;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }

        .user-role {
          margin-left: 6px;
          padding: 0 6px;
          height: 20px;
          line-height: 20px;
          border-radius: var(--radius-full);
          background: var(--bg-muted);
          color: var(--text-secondary);
          font-size: var(--text-xs);
          white-space: nowrap;
        }
      }
    }
  }
}

@keyframes tour-pulse {
  50% {
    opacity: 0.35;
  }
}

/* 窄屏：收起文字标签，保留图标 */
@media screen and (max-width: 1200px) {
  .navbar {
    .display-label,
    .user-role,
    .conn-seen {
      display: none;
    }
  }
}

@media screen and (max-width: 768px) {
  .navbar {
    .breadcrumb-container {
      display: none;
    }

    .conn-status .conn-text {
      display: none;
    }

    .tour-status {
      max-width: 56vw;
    }

    .user-nickname {
      display: none;
    }
  }
}

@media (prefers-reduced-motion: reduce) {
  .navbar .tour-status .tour-dot,
  .navbar .conn-status.is-offline .live-dot {
    animation: none;
  }
}
</style>
