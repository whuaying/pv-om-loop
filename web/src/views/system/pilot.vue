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

    <pv-panel-card class="tokendance-card" title="TokenDance AI 证据研判" tag="只读建议 · 不自动派单">
      <p class="pv-note">使用你的 TokenDance 余额。AI 只总结当前服务端诊断证据；发送前先展示证据摘要供确认，模型输出不会直接确认缺陷或创建工单。</p>
      <div class="pv-strip td-status">
        <span>归因应用：{{ tdStatus?.app_url || '未配置' }}</span>
        <el-tag size="small" :type="tdStatus?.authorized ? 'success' : 'info'">{{ tdStatus?.authorized ? '已授权' : '未授权' }}</el-tag>
        <span v-if="tdStatus?.key_name">Key：{{ tdStatus.key_name }}</span>
      </div>
      <div class="td-actions">
        <el-button v-hasPermi="['system:manage']" type="primary" :disabled="!tdAppConfigured" :loading="tdBusy" @click="authorizeTokenDance">授权 TokenDance</el-button>
        <el-button v-hasPermi="['pilot:replay']" :disabled="!tdStatus?.authorized" :loading="tdBusy" @click="refreshBalance">查询余额</el-button>
        <el-button v-hasPermi="['system:manage']" :disabled="!tdStatus?.authorized" @click="forgetTokenDance">撤销此服务 Key</el-button>
        <el-select v-model="tdKind" style="width:130px"><el-option label="断路/接触异常" value="fuse"/><el-option label="积灰/遮挡" value="dust"/></el-select>
        <el-input v-model="tdQuestion" maxlength="500" placeholder="补充研判问题（可选）" style="max-width:300px" />
        <el-button v-hasPermi="['pilot:replay']" type="warning" :disabled="!tdStatus?.authorized" :loading="tdBusy" @click="prepareTokenDanceContext">生成证据预览</el-button>
      </div>
      <p v-if="!tdAppConfigured" class="pv-note">Web 需同时配置构建变量 VITE_TOKENDANCE_APP_URL 与服务端 PVOM_TOKENDANCE_APP_URL（同一个固定 HTTPS 地址）；桌面 EXE 自动使用 app://pvom-desktop。</p>
      <p v-if="tdBalance" class="pv-note">TokenDance 余额：{{ tdBalance.balance_yuan ?? '—' }} 元（{{ tdBalance.balance_microunits ?? '—' }} 微元）</p>
      <div v-if="tdContext" class="td-context">
        <div class="pv-strip"><b>待发送证据摘要</b><span>SHA-256 {{ tdContext.evidence_snapshot_sha256 }}</span></div>
        <p class="pv-note">{{ tdContext.preview.alarm?.title || '当前无活动告警' }} · {{ tdContext.preview.areas?.join('、') || '范围未确定' }} · {{ tdContext.preview.strings?.length || 0 }} 路电气证据</p>
        <pre class="code-block pv-mono">{{ JSON.stringify(tdContext.preview, null, 2) }}</pre>
        <el-checkbox v-model="tdConfirm" label="我确认将以上诊断摘要发送到 TokenDance 网关" />
        <el-button type="primary" :disabled="!tdConfirm || !tdStatus?.authorized" :loading="tdBusy" @click="runTokenDanceAnalysis">发送并生成研判</el-button>
      </div>
      <div v-if="tdResult?.status === 'payment_required'" class="td-payment">
        <el-alert title="TokenDance 余额不足；Key 仍然有效" type="warning" :closable="false" show-icon />
        <div class="td-actions"><el-input-number v-model="tdAmount" :min="1" :max="100000" :step="1"/><span>元</span>
          <el-button type="warning" :loading="tdBusy" @click="createTokenDancePayment">创建充值会话</el-button></div>
        <p v-if="tdPayment" class="pv-note">电脑端请把以下地址粘贴到二维码工具中展示；本页不会自动跳转或自动打开支付链接。</p>
        <el-input v-if="tdPayment?.payment_url" :model-value="tdPayment.payment_url" readonly />
        <el-button v-if="tdPayment?.alipay_url" link tag="a" :href="tdPayment.alipay_url" target="_blank" rel="noopener">用户点击后打开支付宝 ↗</el-button>
        <p v-if="tdPayment" class="pv-note">支付状态：{{ tdPaymentStatus }} · 到期 {{ new Date(tdPayment.expired_at * 1000).toLocaleString() }}</p>
      </div>
      <div v-if="tdResult?.status === 'completed'" class="td-result">
        <el-alert title="AI 研判完成（仅供复核）" type="success" :closable="false" show-icon />
        <p class="pv-note">模型 {{ tdResult.model }} · App URL {{ tdResult.app_url }} · 证据哈希 {{ tdResult.evidence_snapshot_sha256 }}</p>
        <p v-if="tdResult.cost != null" class="pv-note">实付 {{ tdResult.cost }} · 原价 {{ tdResult.reference_cost ?? '—' }}</p>
        <pre class="code-block pv-mono">{{ tdResult.content }}</pre>
      </div>
      <p v-if="tdMessage" class="pv-note" role="status">{{ tdMessage }}</p>
    </pv-panel-card>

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
import { get as apiGet, post as apiPost, errorMessage } from '@/utils/request'
import { pilotSample, pilotExample } from '@/utils/pilot'

// 页面局部状态：诊断结果、来源说明与回放位置（不写入全站 store）
const data = ref(null)
const source = ref('合成演示')
const index = ref(0)
const tdStatus = ref(null)
// Web 构建期注入固定 HTTPS App URL；EXE 留空，授权地址由服务端按 app://pvom-desktop 解析并经 status 返回。
const tdBuildAppUrl = typeof __TOKENDANCE_APP_URL__ !== 'undefined' ? __TOKENDANCE_APP_URL__ : ''
const tdAppUrl = computed(() => tdStatus.value?.app_url || tdBuildAppUrl)
const tdAppConfigured = computed(() => /^(https:\/\/|app:\/\/)\S+$/.test(tdAppUrl.value || ''))
const tdBalance = ref(null)
const tdContext = ref(null)
const tdResult = ref(null)
const tdPayment = ref(null)
const tdPaymentStatus = ref('等待支付')
const tdConfirm = ref(false)
const tdBusy = ref(false)
const tdKind = ref('fuse')
const tdQuestion = ref('')
const tdAmount = ref(10)
const tdMessage = ref('')
let tdPollTimer = null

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

async function loadTokenDanceStatus() {
  try { tdStatus.value = (await apiGet('/api/tokendance/status')).data }
  catch (err) { tdMessage.value = errorMessage(err) }
}
async function authorizeTokenDance() {
  if (!tdAppConfigured.value) { tdMessage.value = 'Web 需配置固定 HTTPS App URL 并重建；桌面 EXE 使用内置 app:// 地址。'; return }
  try {
    tdBusy.value = true
    // post() 已解包服务端 {code,data} 信封，直接使用返回的 data；App URL 由服务端按来源固定解析。
    const data = await apiPost('/api/tokendance/auth-url', { key_name: 'PV-OM 巡检助手' })
    window.open(data.authorization_url, '_blank', 'noopener,noreferrer')
    tdMessage.value = '已打开 TokenDance 授权页；正在等待回调完成。授权链接只含短期 state/PKCE challenge，不含 Key。'
    let attempts = 0
    const poll = setInterval(async () => {
      attempts += 1
      await loadTokenDanceStatus()
      if (tdStatus.value?.authorized || attempts >= 40) clearInterval(poll)
    }, 3000)
  } catch (err) { tdMessage.value = errorMessage(err) }
  finally { tdBusy.value = false }
}
async function refreshBalance() {
  try { tdBalance.value = (await apiGet('/api/tokendance/balance')).data }
  catch (err) { tdMessage.value = errorMessage(err) }
}
async function forgetTokenDance() {
  try { await apiPost('/api/tokendance/forget', {}); tdStatus.value = { authorized: false }; tdBalance.value = null; tdMessage.value = '本机 TokenDance Key 已移除。' }
  catch (err) { tdMessage.value = errorMessage(err) }
}
async function prepareTokenDanceContext() {
  try {
    tdBusy.value = true; tdConfirm.value = false; tdResult.value = null; tdPayment.value = null
    const response = await apiPost('/api/tokendance/chat', { kind: tdKind.value, question: tdQuestion.value, confirm_context: false })
    tdContext.value = { evidence_snapshot_sha256: response.evidence_snapshot_sha256,
      preview: response.context_preview }
    tdMessage.value = '请检查摘要并勾选确认后再发送。'
  } catch (err) { tdMessage.value = errorMessage(err) }
  finally { tdBusy.value = false }
}
async function runTokenDanceAnalysis(requestId) {
  if (!tdConfirm.value) return
  try {
    tdBusy.value = true
    tdResult.value = await apiPost('/api/tokendance/chat', { kind: tdKind.value, question: tdQuestion.value,
      confirm_context: true, request_id: requestId })
    if (tdResult.value.status === 'payment_required') tdMessage.value = '余额不足。原始研判请求已由服务端短期缓存，支付确认后只会重试一次。'
    else { tdContext.value = null; tdConfirm.value = false }
  } catch (err) { tdMessage.value = errorMessage(err) }
  finally { tdBusy.value = false; await loadTokenDanceStatus() }
}
async function createTokenDancePayment() {
  if (!tdResult.value?.request_id) return
  try {
    tdBusy.value = true
    tdPayment.value = await apiPost('/api/tokendance/payment/session', {
      request_id: tdResult.value.request_id, amount: tdAmount.value
    })
    tdPaymentStatus.value = 'pending'
    pollPayment()
  } catch (err) { tdMessage.value = errorMessage(err) }
  finally { tdBusy.value = false }
}
function pollPayment() {
  clearTimeout(tdPollTimer)
  if (!tdPayment.value || Date.now() / 1000 >= tdPayment.value.expired_at) {
    tdPaymentStatus.value = 'expired'; tdMessage.value = '充值会话已到期，请重新创建。'; return
  }
  tdPollTimer = setTimeout(async () => {
    try {
      const status = await apiPost('/api/tokendance/payment/status', { payment_session_id: tdPayment.value.payment_session_id })
      tdPaymentStatus.value = status.status
      if (status.status === 'paid') {
        clearTimeout(tdPollTimer)
        tdBusy.value = true
        try {
          tdResult.value = await apiPost('/api/tokendance/chat/retry', { payment_session_id: status.payment_session_id,
            kind: tdKind.value, question: tdQuestion.value })
          tdPaymentStatus.value = 'paid · 研判已重试一次'
          tdMessage.value = '已确认平台支付状态为 paid，原请求已自动重试一次。'
        } finally { tdBusy.value = false; await loadTokenDanceStatus() }
      } else if (['failed', 'closed', 'refunded', 'expired'].includes(status.status)) {
        tdMessage.value = `充值会话结束：${status.status}`
      } else pollPayment()
    } catch (err) { tdMessage.value = errorMessage(err); pollPayment() }
  }, 3000)
}

onMounted(loadTokenDanceStatus)
onBeforeUnmount(() => clearTimeout(tdPollTimer))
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
.td-actions { display:flex; align-items:center; flex-wrap:wrap; gap:8px; margin:10px 0; }
.td-context,.td-payment,.td-result { margin-top:var(--space-3); padding:var(--space-3); border:1px solid var(--border-color); border-radius:var(--radius-md); }
.td-status { display:flex; gap:12px; align-items:center; flex-wrap:wrap; }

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
