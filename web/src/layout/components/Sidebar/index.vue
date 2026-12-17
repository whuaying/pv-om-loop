<template>
  <aside :class="['sidebar-container', { compact, night }]" :inert="app.device === 'mobile' && !app.sidebar.opened">
    <router-link v-if="settings.sidebarLogo" class="pv-brand" to="/index" :aria-label="title" @click="dismiss">
      <img :src="logo" alt="" width="34" height="34" />
      <span v-if="mobile">{{ title }}<small>PV OPERATIONS</small></span>
    </router-link>
    <nav v-if="mobile" aria-label="主导航">
      <section v-for="group in groups" :key="group.path" :class="{ admin: adminGroup(group.path) }">
        <button v-if="group.title && !compact" type="button" class="group-label" :aria-expanded="expanded[group.path]" @click="expanded[group.path] = !expanded[group.path]">
          <PvGlyph v-if="adminGroup(group.path)" :name="group.icon" />{{ group.title }}<PvGlyph name="down" />
        </button>
        <template v-if="compact || !group.title || expanded[group.path]">
          <router-link v-for="item in group.links" :key="item.path" :to="item.path" class="nav-entry" :title="compact ? item.title : undefined" :aria-label="item.title" @click="dismiss">
            <PvGlyph :name="item.icon" /><span v-if="!compact">{{ item.title }}</span>
            <b v-if="counts[item.path] && !compact" :class="{ danger: item.icon === 'chart' }">{{ counts[item.path] }}</b>
          </router-link>
        </template>
      </section>
    </nav>
    <nav v-else ref="rail" class="rail" aria-label="主导航" @keydown.esc.prevent="returnFocus" @scroll="selected = ''">
      <section v-for="g in groups" :key="g.path" :class="{ admin: adminGroup(g.path) }">
        <router-link v-if="!g.title" :to="g.links[0].path" class="rail-item nav-entry" :aria-label="g.links[0].title"
          :title="g.links[0].title" @click="dismiss">
          <PvGlyph :name="g.links[0].icon" /><span v-if="!compact">总览</span>
        </router-link>
        <template v-else>
          <button class="rail-item" type="button" :data-section="g.path" :title="compact ? g.title : undefined"
            :aria-label="g.title" :aria-expanded="selected === g.path" :class="{ active: g.links.some(l => l.path === route.path) }"
            @click="openGroup(g.path, $event)" @keydown.right.prevent="openGroup(g.path,$event,true)">
            <PvGlyph :name="sections[g.path]?.[0] || g.icon"/>
            <span v-if="!compact">{{ sections[g.path]?.[1] || g.title }}</span>
            <i v-if="g.links.some(l => counts[l.path])" :class="{ urgent: g.path === '/inspection' && station.activeAlarms.length }"/>
          </button>
          <div v-if="selected === g.path" class="flyout" :style="{ top: menuY + 'px' }" @keydown.left.prevent="returnFocus">
            <h4>{{ g.title }}</h4>
            <router-link v-for="item in g.links" :key="item.path" class="nav-entry" :to="item.path" @click="dismiss">
              <PvGlyph :name="item.icon"/>{{ item.title }}
              <b v-if="counts[item.path]" :class="{ danger: item.icon === 'chart' }">{{ counts[item.path] }}</b>
            </router-link>
          </div>
        </template>
      </section>
    </nav>
  </aside>
</template>

<script setup>
import { onClickOutside, useEventListener } from '@vueuse/core'
import logo from '@/assets/logo/solar.svg'
import useAppStore from '@/store/modules/app'
import useSettingsStore from '@/store/modules/settings'
import useStationStore from '@/store/modules/station'
import { useMenuGroups } from './menu'

const title = import.meta.env.VITE_APP_TITLE
const settings = useSettingsStore()
const app = useAppStore()
const station = useStationStore()
const route = useRoute()
const groups = useMenuGroups()
const compact = computed(() => app.device !== 'mobile' && !app.sidebar.opened)
const night = computed(() => settings.isDark || settings.sideTheme === 'theme-dark')
const mobile = computed(() => app.device === 'mobile')
const expanded = reactive({ '/inspection': true })
const sections = {
  '/inspection': ['pv-drone','巡检'], '/diagnosis': ['form','诊断工单'], '/analysis': ['money','决策'],
  '/system': ['system','系统'], '/platform': ['peoples','平台']
}
const rail = ref()
const selected = ref('')
const menuY = ref(0)
let trigger
async function openGroup(path, e, keyboard = false) {
  trigger = e.currentTarget
  if (!keyboard && selected.value === path) { selected.value = ''; return }
  selected.value = path
  menuY.value = trigger.getBoundingClientRect().top
  await nextTick()
  const menu = rail.value?.querySelector('.flyout')
  if (!menu) return
  menuY.value = Math.max(8, Math.min(menuY.value, window.innerHeight - menu.offsetHeight - 10))
  if (keyboard) menu.querySelector('a')?.focus({ preventScroll: true })
}
function returnFocus() {
  selected.value = ''
  trigger?.focus()
}
onClickOutside(rail, () => { selected.value = '' })
useEventListener(window, 'resize', () => { selected.value = '' })
useEventListener(document, 'focusin', e => {
  if (!rail.value?.contains(e.target)) selected.value = ''
})
const adminGroup = path => path === '/system' || path === '/platform'
const counts = computed(() => ({
  '/inspection/monitor': station.activeAlarms.length,
  '/inspection/missions': station.runningMissions.length,
  '/diagnosis/orders': station.openOrders.length
}))
function dismiss() {
  selected.value = ''
  if (app.device === 'mobile') app.closeSideBar({ withoutAnimation: false })
}
watch(() => route.path, path => {
  const group = groups.value.find(g => g.links.some(item => item.path === path))
  selected.value = ''
  if (group?.title) {
    for (const key in expanded) expanded[key] = false
    expanded[group.path] = true
  }
}, { immediate: true })
</script>

<style lang="scss" scoped>
#app .sidebar-container {
  --nav-ink:var(--text-regular);
  --nav-muted:var(--text-secondary);
  --nav-soft:var(--bg-hover);
  --nav-strong:var(--text-primary);
  --nav-rule:var(--border-light);
  --nav-accent:var(--el-color-primary);
  display:flex; flex-direction:column; background:var(--bg-surface); border-color:var(--nav-rule); padding:0; margin:0; border-radius:0; line-height:1.35;
  &.night {
    background:#102632; --nav-ink:#c2d1d9; --nav-muted:#92aab4; --nav-rule:#243d48; --nav-soft:#1b3541; --nav-accent:#6bdfcd; --nav-strong:#fff;
  }
  .pv-brand {
    display:flex; flex:none; gap:10px; align-items:center; height:74px; padding:0 16px;
    font-size:15.5px; letter-spacing:-.25px; font-weight:700; color:var(--nav-strong); white-space:nowrap;
    small { display:block; margin-top:4px; font:600 10px/1.1 Arial,sans-serif; letter-spacing:1.9px; color:var(--nav-muted) }
  }
  nav { padding:4px 13px 22px; overflow:auto; scrollbar-width:thin; scrollbar-color:var(--nav-rule) transparent; flex:1 }
  section + section { margin-top:13px }
  .group-label, .nav-entry {
    width:100%; font:500 14px/1.4 var(--font-sans); cursor:pointer; background:none; border:none; border-radius:8px; padding:0 13px;
    display:flex; align-items:center; gap:12px; color:var(--nav-ink); height:39px; margin:2px 0; white-space:nowrap;
    transition:color .16s, background-color .16s;
    &:hover { background:var(--nav-soft); color:var(--nav-strong) }
    &:focus-visible { outline:2px solid var(--nav-accent); outline-offset:-2px }
  }
  .group-label {
    color:var(--nav-muted); font-size:var(--text-xs); height:29px;
    svg:last-child { width:14px; margin-left:auto; transition:transform .2s }
    &[aria-expanded=false] svg:last-child { transform:rotate(-90deg) }
  }
  .admin { border-top:1px solid var(--nav-rule); padding-top:12px; margin-top:18px;
    .group-label { font-size:14px; height:39px; color:var(--nav-ink) }
    .nav-entry { padding-left:24px }
  }
  .admin + .admin { border:0; padding:0; margin:0 }
  .nav-entry {
    svg { width:18px; height:18px }
    &.router-link-exact-active {
      background:color-mix(in srgb,var(--nav-accent) 11%,transparent); color:var(--nav-accent); font-weight:650;
      svg { stroke-width:2.1 }
    }
    b { margin-left:auto; padding:1px 6px; color:var(--nav-accent); background:color-mix(in srgb,currentColor 10%,transparent); font-size:12px; border-radius:6px }
    b.danger { color:var(--pv-danger); background:var(--pv-danger-bg) }
  }
  &.compact {
    .pv-brand, .nav-entry { padding:0; justify-content:center }
    nav { padding-inline:10px }
    section + section { margin-top:9px; border-top:1px solid var(--nav-rule); padding-top:9px }
  }
}
@media(max-height:820px) {
  #app .sidebar-container {
    .pv-brand {height:62px}
    .nav-entry, .admin .group-label {height:35px}
    section + section {margin-top:7px}
    .admin {padding-top:7px}
  }
}
#app .app-wrapper:not(.mobile) .sidebar-container {
  .pv-brand { height:58px; justify-content:center; padding:0 }
  .pv-brand img { width:32px; height:32px }
  .rail { display:flex; flex-direction:column; padding:18px 10px 20px; gap:8px; overflow-x:hidden }
  .rail section { margin:0; padding:0; border:0 }
  .rail section:not(.admin) + .admin { margin-top:auto; padding-top:30px }
  .rail-item {
    display:flex; gap:7px; align-items:center; justify-content:center; flex-direction:column;
    border:0; background:none; color:var(--nav-ink); width:100%; height:66px; padding:0;
    cursor:pointer; position:relative; border-radius:14px; font:500 12px/1.25 var(--font-sans);
    transition:color .18s, background-color .18s;
    svg { width:22px; height:22px; stroke-width:1.65 }
    &:hover,&[aria-expanded=true] { background:var(--nav-soft); color:var(--nav-strong) }
    &.active,&.router-link-exact-active {
      background:color-mix(in srgb,var(--nav-accent) 13%,transparent); color:var(--nav-accent); font-weight:650;
      svg {stroke-width:2}
      &:before { content:''; position:absolute; left:-9px; top:12px; bottom:12px; width:3px; border-radius:0 3px 3px 0; background:var(--nav-accent) }
    }
    i { position:absolute; left:calc(50% + 10px); top:10px; width:7px; height:7px; background:var(--nav-accent); border-radius:50% }
    i.urgent { background:var(--pv-danger) }
    &:focus-visible { outline:2px solid var(--nav-accent); outline-offset:-2px }
  }
  .flyout {
    position:fixed; left:90px; z-index:1; width:220px; max-height:calc(100dvh - 18px); overflow:auto; padding:10px;
    background:var(--bg-surface); border:1px solid var(--border-light); border-radius:16px; box-shadow:0 10px 34px #122e431a,0 2px 6px #122e4309;
    --nav-ink:var(--text-regular); --nav-soft:var(--bg-hover); --nav-accent:var(--el-color-primary); --nav-strong:var(--text-primary);
    h4 { margin:5px 12px 10px; color:var(--text-secondary); font:500 12px/1.4 var(--font-sans) }
    .nav-entry { justify-content:flex-start; padding:0 12px; height:42px }
  }
  &.compact {
    .rail { padding-inline:9px }
    .rail-item { height:46px }
    .flyout { left:68px }
  }
}
@media (max-height:660px) {
  #app .app-wrapper:not(.mobile) .sidebar-container .rail { gap:3px; padding-block:6px }
}
</style>
