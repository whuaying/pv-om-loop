<template>
  <div class="app-container pv-page">
    <pv-page-header more-permission="pilot:replay" title="数据接入与诊断回放" description="隔离分析 · 导入数据不会直接触发派单或设备操作">
      <template #actions>
        <el-button v-hasPermi="['pilot:replay']" type="primary" @click="run('sample')">加载示例</el-button>
        <el-button v-hasPermi="['pilot:replay']" @click="run('sample-low')">低辐照示例</el-button>
      </template>
      <template #more>
        <el-upload
          v-hasPermi="['pilot:replay']"
          class="pilot-upload"
          :auto-upload="false"
          :show-file-list="false"
          accept=".json"
          :on-change="onFile"
        >
          <el-button>导入 JSON</el-button>
        </el-upload>
        <el-button v-hasPermi="['pilot:replay']" @click="run('feed')">读取网关</el-button>
      </template>
    </pv-page-header>

    <!-- 诊断结果回放：本地状态，不进入全站 store，也不会触发派单 -->
    <pv-panel-card :title="data ? `${source} · ${data.asset} · ${data.count} 个采样点` : '第一步 · 加载示例、导入数据或读取网关'">
      <p class="pv-note">
        低于同组中位数 20% 提示断路。同组和目标电流均低于清洁参考的 80% 提示积灰。连续三点才输出判断，缺测或间隔超过一分钟重新累计。
        样本携带辐照与组件温度时按标准测试条件归一化（低辐照 200 W/m² 以下不做比较，标注“辐照不足”），低辐照示例演示晨昏时段仍能正确判别断路。阈值仅供演示。
      </p>

      <template v-if="data">
        <div class="pv-strip replay-strip">
          <b>回放 {{ index + 1 }} / {{ rows.length }}</b>
          <span>数据不足 {{ insufficientCount }} 点</span>
          <el-tag size="small" effect="light" :type="currentRow?.decision === '正常' ? 'success' : 'warning'">{{ currentRow?.decision }}</el-tag>
        </div>
        <p class="model-line">外部模型输出　{{ data.model }}</p>
        <el-slider v-model="index" class="replay-slider" :min="0" :max="rows.length - 1" :show-tooltip="false" aria-label="回放采样点" />
        <el-table :data="pagedRows" size="small">
          <el-table-column prop="ts" label="采样时刻" min-width="150" show-overflow-tooltip />
          <el-table-column label="电流 A" width="90" align="right">
            <template #default="{ row }">{{ row.current ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="同组中位数 A" width="120" align="right">
            <template #default="{ row }">{{ row.baseline ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="辐照 W/m²" width="100" align="right">
            <template #default="{ row }">{{ row.irradiance ?? '—' }}</template>
          </el-table-column>
          <el-table-column label="归一化 A" width="100" align="right">
            <template #default="{ row }">{{ row.normCurrent ?? '—' }}</template>
          </el-table-column>
          <el-table-column prop="label" label="规则" min-width="110" />
          <el-table-column prop="run" label="连续点数" width="90" align="center" />
          <el-table-column label="结论" width="90" align="center">
            <template #default="{ row }">
              <el-tag size="small" effect="light" :type="row.decision === '正常' ? 'success' : 'warning'">{{ row.decision }}</el-tag>
            </template>
          </el-table-column>
        </el-table>
      </template>
    </pv-panel-card>

    <TokenDancePanel class="tokendance-card" />

    <!-- 数据格式与接口 -->
    <pv-panel-card class="format-card" title="数据格式与接口">
      <p class="pv-note">POST /api/webhooks/telemetry　·　modelResult 可携带外部模型结论。仅保存最近一批，需另行归档。</p>
      <pre class="code-block pv-mono">{{ JSON.stringify(pilotExample(), null, 2) }}</pre>
    </pv-panel-card>
  </div>
</template>

<script setup name="Pilot">
import { ElMessage } from 'element-plus'
import { getFeed, replayTelemetry } from '@/api/station'
import { errorMessage } from '@/utils/request'
import TokenDancePanel from '@/components/TokenDancePanel.vue'
import { pilotSample, pilotExample } from '@/utils/pilot'

// 页面局部状态：诊断结果、来源说明与回放位置（不写入全站 store）
const data = ref(null)
const source = ref('合成演示')
const index = ref(0)

const rows = computed(() => data.value?.results || [])
const currentRow = computed(() => rows.value[index.value] || null)
const insufficientCount = computed(() => rows.value.filter(x => x.label === '数据不足').length)

/** 回放窗口：当前点往前最多 10 条，最新在上 */
const pagedRows = computed(() => rows.value.slice(Math.max(0, index.value - 9), index.value + 1).reverse())

/**
 * 三种来源：feed 读取网关最近一批；sample 合成演示；file 本地导入 JSON。
 * 数据只做隔离分析，不触发派单或设备操作。
 */
async function run(kind, file) {
  try {
    let d
    if (kind === 'feed') {
      const res = await getFeed()
      d = res.data
    } else if (kind === 'sample') {
      d = await replayTelemetry(pilotSample())
    } else if (kind === 'sample-low') {
      d = await replayTelemetry(pilotSample({ lowSun: true }))
    } else {
      d = await replayTelemetry(JSON.parse(await file.text()))
    }
    if (!d) throw new Error('暂未收到外部遥测')
    data.value = d
    source.value = kind === 'feed' ? '网关上报' : kind === 'sample' ? '合成演示' : kind === 'sample-low' ? '低辐照演示' : '本地导入'
    index.value = d.results.length - 1
  } catch (err) {
    ElMessage.error(errorMessage(err))
  }
}

function onFile(file) {
  if (!file?.raw) return
  run('import', file.raw)
}
</script>

<style lang="scss" scoped>
.pilot-upload {
  display: inline-block;
}

.replay-strip {
  margin-top: var(--space-3);
}

.model-line {
  margin: var(--space-2) 0 0;
  font-size: var(--pv-size);
  color: var(--text-primary);
}

.replay-slider {
  margin: var(--space-2) 0 var(--space-3);
}

.format-card {
  margin-top: var(--space-4);
}

.tokendance-card { margin-top: var(--space-4); }

.code-block {
  margin: var(--space-2) 0 0;
  padding: var(--space-3);
  max-height: 420px;
  overflow: auto;
  border-radius: var(--radius-md);
  background: var(--bg-surface-2);
  color: var(--text-primary);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
