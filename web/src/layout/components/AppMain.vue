<template>
  <section class="app-main">
    <div v-if="!station.loaded && !station.offline" class="pv-loading" role="status">
      <span>正在读取场站数据…</span>
      <el-skeleton :rows="6" animated />
    </div>
    <router-view v-else v-slot="{ Component, route }">
      <transition name="fade-transform" mode="out-in">
        <keep-alive :include="tagsViewStore.cachedViews">
          <component :is="Component" :key="route.path" />
        </keep-alive>
      </transition>
    </router-view>
  </section>
</template>

<script setup>
import useStationStore from '@/store/modules/station'
const station = useStationStore()
import useTagsViewStore from '@/store/modules/tagsView'

const tagsViewStore = useTagsViewStore()
</script>

<style lang="scss" scoped>
.pv-loading { padding:32px; display:grid; gap:24px; color:var(--text-secondary) }
.app-main {
  /* 56 = navbar */
  min-height: calc(100vh - 56px);
  width: 100%;
  position: relative;
  overflow: hidden;
  isolation: isolate;
}

/* The full-screen GIS workbench must cover the fixed navigation above this stacking context. */
.app-main:has(.gis-dual-card.is-full) {
  z-index: 1800;
}

.fixed-header + .app-main {
  overflow-y: auto;
  scrollbar-gutter: auto;
  height: calc(100vh - 56px);
  min-height: 0px;
}

.fixed-header + .app-main {
  margin-top: 56px;
}

.hasTagsView {
  .app-main {
    /* 96 = navbar + tags-view = 56 + 40 */
    min-height: calc(100vh - 96px);
  }

  .fixed-header + .app-main {
    margin-top: 96px;
    height: calc(100vh - 96px);
    min-height: 0px;
  }
}

/* 移动端 fixed-header 优化：为底部固定的工单操作栏留出空间 */
@media screen and (max-width: 991px) {
  .fixed-header + .app-main {
    padding-bottom: max(60px, calc(constant(safe-area-inset-bottom) + 40px));
    padding-bottom: max(60px, calc(env(safe-area-inset-bottom) + 40px));
    overscroll-behavior-y: none;
  }

  .hasTagsView .fixed-header + .app-main {
    padding-bottom: max(60px, calc(constant(safe-area-inset-bottom) + 40px));
    padding-bottom: max(60px, calc(env(safe-area-inset-bottom) + 40px));
    overscroll-behavior-y: none;
  }
}

@supports (-webkit-touch-callout: none) {
  @media screen and (max-width: 991px) {
    .fixed-header + .app-main {
      padding-bottom: max(17px, calc(constant(safe-area-inset-bottom) + 10px));
      padding-bottom: max(17px, calc(env(safe-area-inset-bottom) + 10px));
      height: calc(100svh - 56px);
      height: calc(100dvh - 56px);
    }

    .hasTagsView .fixed-header + .app-main {
      padding-bottom: max(17px, calc(constant(safe-area-inset-bottom) + 10px));
      padding-bottom: max(17px, calc(env(safe-area-inset-bottom) + 10px));
      height: calc(100svh - 96px);
      height: calc(100dvh - 96px);
    }
  }
}
</style>

<style lang="scss">
::-webkit-scrollbar {
  width: 6px;
  height: 6px;
}

::-webkit-scrollbar-track {
  background-color: var(--bg-muted);
}

::-webkit-scrollbar-thumb {
  background-color: var(--border-base);
  border-radius: 3px;
}

@media (prefers-reduced-motion: reduce) {
  .fade-transform-enter-active,
  .fade-transform-leave-active {
    transition: none;
  }
}
</style>
