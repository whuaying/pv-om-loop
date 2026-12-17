<template>
  <div>
    <button type="button" :aria-label="isFullscreen ? '退出全屏' : '全屏'" @click="toggle"><PvGlyph name="fullscreen" />{{ isFullscreen ? "退出全屏" : "全屏显示" }}</button>
  </div>
</template>

<script setup>
import { useFullscreen } from '@vueuse/core'

const { isFullscreen, toggle } = useFullscreen()
</script>

<style lang='scss' scoped>
.screenfull-svg {
  display: inline-block;
  cursor: pointer;
  fill: var(--text-regular);
  width: 20px;
  height: 20px;
  vertical-align: 10px;
}
</style>