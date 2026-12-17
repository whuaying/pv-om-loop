<template>
  <button class="jump-trigger" type="button" aria-label="搜索页面" aria-keyshortcuts="Control+k Meta+k" @click="open">
    <PvGlyph name="search" /><span>搜索页面</span><kbd>Ctrl K</kbd>
  </button>
  <el-dialog v-model="visible" title="搜索页面" append-to-body width="min(92vw, 540px)" top="12vh" @opened="input?.focus()">
    <el-input ref="input" v-model.trim="query" placeholder="输入页面名称或路径，例如 清洗" clearable size="large"
      aria-label="搜索页面" @keydown.down.prevent="cycle(1)" @keydown.up.prevent="cycle(-1)" @keydown.enter.prevent="enter" />
    <div ref="list" class="search-results">
      <button v-for="(page,i) in pages" :key="page.path" type="button" :class="{selected:i===selected}" @mousemove="selected=i" @click="visit(page)">
        <PvGlyph :name="page.icon"/>{{ page.title }}<small>{{ page.group }}</small><PvGlyph name="right" />
      </button>
      <p v-if="!pages.length" class="pv-note">没有匹配的页面，请换个关键词。</p>
    </div>
  </el-dialog>
</template>

<script setup>
import { useMenuGroups } from './Sidebar/menu'
const groups = useMenuGroups()
const router = useRouter()
const visible = ref(false)
const input = ref()
const query = ref('')
const selected = ref(0)
const list = ref()
const pages = computed(() => groups.value.flatMap(g => g.links.map(item => ({...item, group:g.title || '工作台'})))
  .filter(item => (item.group + item.title + item.path).toLowerCase().includes(query.value.toLowerCase())))
watch(query, () => { selected.value = 0; if (list.value) list.value.scrollTop = 0 })
function open() {
  query.value = ''
  selected.value = 0
  visible.value = true
  if (list.value) list.value.scrollTop = 0
}
function shortcut(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k' && !e.isComposing) {
    e.preventDefault()
    if (![...document.querySelectorAll('.el-overlay')].some(el => el.getClientRects().length)) open()
  }
}
function cycle(delta) {
  if (!pages.value.length) return
  selected.value = (selected.value + delta + pages.value.length) % pages.value.length
  list.value.children[selected.value]?.scrollIntoView({block:'nearest'})
}
function enter(e) { if(!e.isComposing && pages.value.length) visit(pages.value[selected.value]) }
function visit(page) { visible.value = false; router.push(page.path) }
onMounted(() => window.addEventListener('keydown',shortcut))
onBeforeUnmount(() => window.removeEventListener('keydown',shortcut))
</script>

<style scoped lang="scss">
.jump-trigger, .search-results button {
  display:flex; align-items:center; gap:9px; height:36px; color:var(--text-secondary); cursor:pointer; font:400 var(--text-sm) var(--font-sans);
  background:var(--bg-surface-2); border:1px solid var(--border-light); border-radius:var(--radius-md); padding:0 11px;
  &:hover, &.selected {color:var(--el-color-primary); background:var(--pv-info-bg)}
}
.jump-trigger {
  width:clamp(170px,15vw,232px); margin-left:auto; margin-right:24px;
  kbd {font:500 11px var(--font-sans); margin-left:auto; border:1px solid var(--border-base); background:var(--bg-surface); border-radius:4px; padding:1px 5px}
}
.search-results {
  max-height:49vh; overflow:auto; margin-top:12px;
  button {width:100%; background:none; color:var(--text-primary); font-size:var(--text-base); border:none; height:43px}
  small {margin-left:auto; color:var(--text-secondary)}
}
@media(max-width:1230px) {
  .jump-trigger {width:34px; padding:0; justify-content:center; background:none; border:0; font-size:15px; margin-right:10px}
  .jump-trigger span,.jump-trigger kbd {display:none}
}
</style>
