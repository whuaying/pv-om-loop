<template>
  <div ref="surface" class="sunlight" aria-hidden="true"><i/><b/></div>
</template>

<script setup>
// 局部光晕分成两个缓动速度。静置后淡出并停止绘制，不跟踪页面其它区域。
import { useEventListener, useMediaQuery } from '@vueuse/core'

const surface = ref()
const allow = useMediaQuery('(any-pointer:fine) and (prefers-reduced-motion:no-preference)')
let frame = 0, pause = 0, last = 0
let x = 0, y = 0, nearX = 0, nearY = 0, farX = 0, farY = 0
function draw(t) {
  const elapsed = Math.min(54, t - last)
  last = t
  const near = 1 - Math.exp(-elapsed / 75)
  const far = 1 - Math.exp(-elapsed / 205)
  nearX += (x - nearX) * near
  nearY += (y - nearY) * near
  farX += (x - farX) * far
  farY += (y - farY) * far
  const style = surface.value.style
  style.setProperty('--x', nearX + 'px')
  style.setProperty('--y', nearY + 'px')
  style.setProperty('--u', farX + 'px')
  style.setProperty('--v', farY + 'px')
  frame = Math.abs(x - farX) + Math.abs(y - farY) > .24 ? requestAnimationFrame(draw) : 0
}
function end() {
  if (frame) cancelAnimationFrame(frame)
  clearTimeout(pause)
  frame = 0
  surface.value?.classList.remove('lit')
}
function move(e) {
  if (e.pointerType !== 'mouse' || !allow.value || document.hidden) return
  const el = surface.value
  const rect = el.getBoundingClientRect()
  x = e.clientX - rect.left
  y = e.clientY - rect.top
  if (!el.classList.contains('lit')) {
    nearX = farX = x
    nearY = farY = y
    el.classList.add('lit')
  }
  if (!frame) frame = requestAnimationFrame(draw)
  clearTimeout(pause)
  pause = setTimeout(end, 1050)
}
const banner = computed(() => surface.value?.parentElement)
useEventListener(banner, 'pointermove', move, { passive:true })
useEventListener(banner, ['pointerleave','pointercancel'], end)
useEventListener(document, 'visibilitychange', end)
watch(allow, end)
onDeactivated(end)
onBeforeUnmount(end)
</script>

<style scoped>
.sunlight {
  --x:0px; --y:0px; --u:0px; --v:0px;
  position:absolute; inset:0; pointer-events:none; overflow:hidden;
  opacity:0; transition:opacity .66s ease-out;
}
.sunlight.lit {opacity:1; transition-duration:.2s}
i,b { display:block; position:absolute; top:0; left:0; border-radius:50% }
i { width:480px; height:330px; margin:-165px -240px; transform:translate(var(--u),var(--v));
    background:radial-gradient(ellipse, #6ad8dc77, #69cce751 31%, transparent 71%) }
b { width:300px; height:240px; margin:-120px -150px; transform:translate(var(--x),var(--y));
    background:radial-gradient(ellipse, #fffcefc9, #fff4c658 36%, transparent 70%) }
.sunlight:after {
  content:''; position:absolute; inset:0;
  background:
    radial-gradient(circle at 1px 1px,#fff 1px,transparent 1.65px) 0 0 / 40px 40px,
    linear-gradient(90deg,#ffffff52 1px,transparent 1px) 0 0 / 40px 40px,
    linear-gradient(#ffffff52 1px,transparent 1px) 0 0 / 40px 40px;
  mask-image:radial-gradient(ellipse 190px 142px at var(--x) var(--y),black,transparent);
}
@media(prefers-reduced-motion:reduce), (any-pointer:none) { .sunlight { display:none } }
</style>
