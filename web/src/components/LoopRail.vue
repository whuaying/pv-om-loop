<template>
  <div v-if="loop.active" class="loop-rail" :class="{ 'is-folded': loop.folded, 'is-error': !!loop.error, 'is-done': loop.completed }">
    <div class="loop-bar">
      <div class="loop-head">
        <span class="loop-badge">{{ stepNo }} / {{ loop.total }}</span>
        <div class="loop-titles">
          <strong class="loop-title">{{ loop.completed ? '本场结束 · 两起告警，三单复核' : loop.currentTitle }}</strong>
          <span v-if="!loop.folded" class="loop-note">{{ loop.noteText }}</span>
        </div>
      </div>
      <div class="loop-actions">
        <button
          v-show="!loop.folded"
          class="loop-btn is-primary"
          :disabled="primaryDisabled"
          @click="loop.manualStep()"
        >{{ primaryLabel }}</button>
        <template v-if="!loop.completed">
          <button v-if="loop.mode !== 'auto'" v-show="!loop.folded" class="loop-btn" @click="loop.setAuto()">自动演示</button>
          <template v-else>
            <button v-show="!loop.folded" class="loop-btn" @click="loop.paused ? loop.resume() : loop.pause()">{{ loop.paused ? '继续' : '暂停' }}</button>
            <button v-show="!loop.folded" class="loop-btn" @click="loop.toManual()">手动实操</button>
          </template>
        </template>
        <button v-else v-show="!loop.folded" class="loop-btn" @click="loop.restart()">重新演练</button>
        <button class="loop-btn is-icon" :title="loop.folded ? '展开引导' : '收起引导'" @click="loop.folded = !loop.folded">{{ loop.folded ? '＋' : '－' }}</button>
        <button class="loop-btn is-icon" title="退出演练" @click="confirmExit">×</button>
      </div>
    </div>
    <div class="loop-progress"><i :style="{ width: loop.progressPct + '%' }"></i></div>
  </div>
</template>

<script setup>
import { computed, onMounted, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import useLoopStore from '@/store/modules/loop'

const loop = useLoopStore()
const stepNo = computed(() => String(Math.min(loop.stepIndex + 1, loop.total)).padStart(2, '0'))

const primaryDisabled = computed(() => loop.busy || loop.completed || loop.mode === 'auto')
const primaryLabel = computed(() => {
  if (loop.completed) return '本场已完成'
  if (loop.busy) return '执行中…'
  if (loop.mode === 'auto') return loop.paused ? '已暂停' : '自动运行中…'
  return loop.currentLabel
})

watch(() => loop.active, (on) => {
  document.body.classList.toggle('loop-active', !!on)
}, { immediate: true })

function confirmExit() {
  ElMessageBox.confirm('退出后将停止演练并恢复原有演示数据，确定退出本场闭环演练？', '退出闭环演练', {
    confirmButtonText: '退出演练',
    cancelButtonText: '继续演练',
    type: 'warning'
  }).then(() => loop.stop()).catch(() => {})
}

onMounted(() => loop.attach())
</script>

<style lang="scss">
body.loop-active .app-main {
  padding-bottom: 128px;
}
body.loop-active .pv-footer,
body.loop-active .footer {
  padding-bottom: 128px;
}
@media print {
  .loop-rail { display: none !important; }
}
</style>

<style lang="scss" scoped>
.loop-rail {
  position: fixed;
  left: 50%;
  bottom: 14px;
  transform: translateX(-50%);
  width: min(980px, calc(100vw - 28px));
  z-index: 1800;
  background: linear-gradient(135deg, #102d39 0%, #0c2430 100%);
  color: #eaf6f4;
  border: 1px solid rgba(96, 226, 198, 0.28);
  border-radius: 14px;
  box-shadow: 0 12px 32px rgba(4, 20, 28, 0.38);
  overflow: hidden;
  font-family: inherit;
}
.loop-bar {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 11px 14px 10px 16px;
}
.loop-head {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  flex: 1;
}
.loop-badge {
  flex: none;
  padding: 3px 9px;
  border-radius: 999px;
  background: rgba(96, 226, 198, 0.14);
  color: #77eed2;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.04em;
  font-variant-numeric: tabular-nums;
}
.loop-titles {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.loop-title {
  font-size: 15px;
  font-weight: 700;
  line-height: 1.35;
  color: #ffffff;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.loop-note {
  font-size: 12.5px;
  line-height: 1.45;
  color: rgba(226, 244, 240, 0.78);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.is-error .loop-note { color: #ffb3a8; }
.loop-actions {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.loop-btn {
  height: 34px;
  padding: 0 14px;
  border-radius: 9px;
  border: 1px solid rgba(140, 214, 204, 0.3);
  background: rgba(255, 255, 255, 0.06);
  color: #dff4f0;
  font-size: 13px;
  font-weight: 600;
  line-height: 1;
  cursor: pointer;
  transition: background 0.16s, border-color 0.16s, opacity 0.16s;
  white-space: nowrap;
}
.loop-btn:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.13);
  border-color: rgba(140, 214, 204, 0.55);
}
.loop-btn.is-primary {
  background: #60e2c6;
  border-color: #60e2c6;
  color: #0b2a33;
  font-weight: 700;
  min-width: 98px;
}
.loop-btn.is-primary:hover:not(:disabled) {
  background: #7eecd4;
  border-color: #7eecd4;
}
.loop-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.loop-btn.is-icon {
  width: 34px;
  padding: 0;
  font-size: 16px;
  font-weight: 500;
}
.loop-progress {
  height: 3px;
  background: rgba(255, 255, 255, 0.08);
}
.loop-progress i {
  display: block;
  height: 100%;
  background: linear-gradient(90deg, #2fbfa6, #60e2c6);
  transition: width 0.35s ease;
}
.is-done .loop-progress i { background: #60e2c6; }

@media (max-width: 760px) {
  .loop-rail {
    bottom: 8px;
    width: calc(100vw - 16px);
    border-radius: 12px;
  }
  .loop-bar {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
    padding: 10px 12px 9px;
  }
  .loop-titles { gap: 2px; }
  .loop-note { white-space: normal; }
  .loop-actions { justify-content: flex-start; gap: 6px; }
  .loop-btn { height: 36px; padding: 0 12px; }
  .loop-btn.is-primary { flex: 1; }
  body.loop-active .app-main { padding-bottom: 170px; }
}
</style>