<template>
  <pv-panel-card class="td-panel" title="TokenDance · 参赛商业闭环" tag="OAuth · 应用归因 · 充值重试">
    <div class="td-stack">
      <div class="td-row">
        <el-tag :type="status?.authorized ? 'success' : 'info'">{{ status?.authorized ? '已授权' : '等待用户授权' }}</el-tag>
        <template v-if="status?.app_url">
          <span>App URL</span><code>{{ status.app_url }}</code>
        </template>
      </div>
      <div v-if="canManage && status && !status.authorized">
        <el-button type="primary" :loading="busy" @click="authorize">使用 TokenDance OAuth 授权</el-button>
      </div>
      <div v-if="status?.authorized && canReview" class="td-row">
        <el-button :disabled="busy" @click="refreshBalance">查询余额</el-button>
        <el-button :loading="pricingLoading" @click="loadPricing">查询折扣价</el-button>
        <el-button v-if="canManage" text type="danger" :disabled="busy || paymentActive" @click="forgetKey">
          撤销此设备授权
        </el-button>
      </div>
      <div v-if="balance" class="td-row" aria-live="polite">
        <div v-for="entry in balanceEntries" :key="entry.field" class="td-metric">
          <span>{{ entry.label }}</span><b>¥{{ formatMicros(balance[entry.field]) }}</b>
        </div>
      </div>
      <form v-if="status?.authorized && canManage" class="td-row" @submit.prevent="redeem">
        <el-input v-model="redeemCode" class="td-input" maxlength="256" aria-label="TokenDance 兑换码" placeholder="输入 TokenDance 兑换码" clearable />
        <el-button native-type="submit" :disabled="!redeemCode.trim() || busy">兑换额度</el-button>
        <span v-if="redeemReceipt" class="pv-note" role="status">{{ redeemReceipt }}</span>
      </form>
      <div v-if="latestUsage" class="td-box td-row" aria-live="polite">
        <b>最近调用价格</b>
        <span v-if="latestUsage.model_slug">{{ latestUsage.model_slug }}</span>
        <time v-if="latestUsage.created_at" :datetime="latestUsage.created_at" class="pv-note">{{ new Date(latestUsage.created_at).toLocaleString() }}</time>
        <span v-if="latestUsage.cost != null">实付 ¥{{ formatMicros(latestUsage.cost) }}</span>
        <span v-if="latestUsage.reference_cost != null">原价 ¥{{ formatMicros(latestUsage.reference_cost) }}</span>
        <el-tag v-if="discount" :type="discount.type">{{ discount.label }}</el-tag>
        <span v-if="latestUsage.reference_cost == null" class="pv-note">暂无参考原价</span>
        <span v-if="latestUsage.total_tokens != null" class="pv-note">{{ latestUsage.total_tokens }} tokens</span>
      </div>
      <p v-if="pricingMessage" class="pv-note" role="status">{{ pricingMessage }}</p>

      <template v-if="canReview">
        <div v-if="status?.authorized" class="td-row">
          <el-select v-model="kind" class="td-kind" aria-label="研判类型" :disabled="busy || awaitingPayment" @change="clearPreview">
            <el-option label="断路／接触异常" value="fuse" />
            <el-option label="积灰／遮挡" value="dust" />
          </el-select>
          <el-input v-model="question" class="td-input" maxlength="500" aria-label="补充研判问题" placeholder="补充研判问题（可选）" :disabled="busy || awaitingPayment" @input="clearPreview" />
          <el-button type="warning" :loading="busy" :disabled="awaitingPayment" @click="prepareReview">生成证据预览</el-button>
        </div>
        <details v-if="historyRows.length && status?.authorized">
          <summary>本标签页研判历史（最近 8 条）</summary>
          <details v-for="(row,i) in historyRows" :key="i">
            <summary>{{ row.model }} · {{ row.evidence_snapshot_sha256?.slice(0,12) }}</summary>
            <p>{{ row.content }}</p>
          </details>
        </details>
        <section v-if="preview" class="td-box">
          <b>待发送证据摘要</b>
          <p class="pv-note">{{ preview.context_preview?.alarm?.title || '当前无活动告警' }} · {{ preview.context_preview?.areas?.join('、') || '范围未确定' }}</p>
          <details>
            <summary>查看完整证据与 SHA-256</summary>
            <p class="pv-note td-hash">{{ preview.evidence_snapshot_sha256 }}</p>
            <pre>{{ JSON.stringify(preview.context_preview, null, 2) }}</pre>
          </details>
          <div class="td-row">
            <el-checkbox v-model="confirmed" label="我确认将以上诊断摘要发送到 TokenDance 网关" />
            <el-button type="primary" :disabled="!confirmed || busy" @click="runReview">发送并生成研判</el-button>
          </div>
        </section>

        <section v-if="awaitingPayment" class="td-box">
          <el-alert title="TokenDance 余额不足，原请求已暂存" type="warning" :closable="false" show-icon />
          <div class="td-row">
            <el-input-number v-model="amount" :min="1" :max="100000" :precision="0" aria-label="充值金额（元）" :disabled="paymentActive" />
            <span>元</span>
            <el-button type="warning" :disabled="busy || paymentActive || !amount" @click="createPayment">创建充值会话</el-button>
          </div>
          <div v-if="payment" class="td-stack">
            <el-input v-if="payment.payment_url" :model-value="payment.payment_url" aria-label="充值链接" readonly />
            <div class="td-row">
              <el-button v-if="payment.alipay_url && paymentStatus === 'pending'" link tag="a" :href="payment.alipay_url" target="_blank" rel="noopener">打开支付宝支付 ↗</el-button>
              <el-button v-if="paymentActive" :disabled="checkingPayment" @click="checkPayment">检查支付状态</el-button>
              <p class="pv-note" role="status">{{ paymentLabels[paymentStatus] || paymentStatus }}</p>
            </div>
          </div>
          <el-button v-if="!paymentActive" text :disabled="busy" @click="discardReview">取消本次研判</el-button>
        </section>

        <section v-if="result?.status === 'completed'" class="td-box">
          <el-alert title="AI 研判完成（仅供人工复核）" type="success" :closable="false" show-icon />
          <p v-if="paymentStatus === 'paid'" class="pv-note">充值已到账，原请求已自动重试一次。</p>
          <p class="pv-note td-hash">模型 {{ result.model }} · App URL {{ result.app_url }} · 证据 SHA-256 {{ result.evidence_snapshot_sha256 }}</p>
          <div v-if="result.cost != null || result.reference_cost != null" class="td-row">
            <span v-if="result.cost != null">本次实付 ¥{{ formatMicros(result.cost) }}</span>
            <span v-if="result.reference_cost != null">本次原价 ¥{{ formatMicros(result.reference_cost) }}</span>
          </div>
          <pre>{{ result.content }}</pre>
        </section>
      </template>

      <div class="td-row">
        <el-button :disabled="demoStep === 'retrying'" @click="demoStep = 'insufficient'">演示余额不足流程</el-button>
      </div>
      <section v-if="demoStep" class="td-box">
        <div class="td-row">
          <el-tag type="info">演示模拟</el-tag>
          <span class="pv-note">此流程使用模拟余额、支付和研判结果。</span>
          <el-button text @click="closeDemo">关闭演示</el-button>
        </div>
        <el-alert :title="demoLabels[demoStep]" :type="demoStep === 'completed' ? 'success' : 'warning'" :closable="false" show-icon />
        <el-button v-if="demoStep === 'insufficient'" type="warning" @click="simulateRecharge">模拟充值到账并重试</el-button>
      </section>
      <el-alert v-if="message" :title="message" :type="messageType" :closable="false" show-icon />
    </div>
  </pv-panel-card>
</template>

<script setup>
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue'
import { errorMessage, get, post } from '@/utils/request'
import useUserStore from '@/store/modules/user'

const user = useUserStore()
const canManage = computed(() => user.can('system:manage'))
const canReview = computed(() => user.can('pilot:replay'))
const status = ref(null)
const balance = ref(null)
const latestUsage = ref(null)
const pricingLoading = ref(false)
const pricingMessage = ref('')
const redeemCode = ref('')
const redeemReceipt = ref('')
const kind = ref('fuse')
const question = ref('')
const preview = ref(null)
const confirmed = ref(false)
const result = ref(null)
const amount = ref(10)
const payment = ref(null)
const storageKey = 'pvom-review:' + user.id
const historyRows = ref(JSON.parse(sessionStorage.getItem(storageKey) || '[]'))
watch(result, row => {
  if (row?.status === 'completed') {
    historyRows.value = [row, ...historyRows.value].slice(0, 8)
    sessionStorage.setItem(storageKey, JSON.stringify(historyRows.value))
  }
})
const paymentStatus = ref('')
const checkingPayment = ref(false)
const busy = ref(false)
const message = ref('')
const messageType = ref('info')
const demoStep = ref('')

const awaitingPayment = computed(() => result.value?.status === 'payment_required')
const paymentActive = computed(() => awaitingPayment.value && ['pending', 'paid'].includes(paymentStatus.value))
const balanceEntries = computed(() => [
  { field: 'balance_microunits', label: '剩余额度' },
  { field: 'credits_microunits', label: '累计额度' },
  { field: 'credits_used_microunits', label: '已使用' },
].filter(({ field }) => balance.value?.[field] != null))
const discount = computed(() => {
  const cost = latestUsage.value?.cost
  const original = latestUsage.value?.reference_cost
  if (!Number.isFinite(cost) || !Number.isFinite(original) || original <= 0) return null
  const saved = (1 - cost / original) * 100
  if (saved < 0) return { label: `高于原价 ${percent.format(-saved)}%`, type: 'warning' }
  if (saved === 0) return { label: '原价', type: 'info' }
  return { label: `优惠 ${percent.format(saved)}% · 实付 ${percent.format(cost / original * 10)} 折`, type: 'success' }
})
const percent = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1 })
const paymentLabels = {
  pending: '等待支付到账',
  paid: '充值已到账，正在恢复原请求',
  failed: '支付失败，可以重新创建充值会话',
  closed: '充值会话已关闭',
  refunded: '充值已退款',
  expired: '充值会话已过期',
}
const demoLabels = {
  insufficient: '余额不足，原请求已暂存',
  retrying: '模拟充值已到账，正在自动重试原请求',
  completed: '模拟充值已到账，原请求已自动重试一次',
}

let authTimer
let paymentTimer
let demoTimer
let active = true

function formatMicros(value) {
  return Number.isFinite(value) ? (value / 1_000_000).toFixed(6).replace(/\.?0+$/, '') : '—'
}

async function runAction(action) {
  if (busy.value) return
  busy.value = true
  message.value = ''
  try {
    await action()
  } catch (error) {
    messageType.value = 'warning'
    message.value = errorMessage(error)
    if (message.value.includes("重新预览")) clearPreview()
  } finally {
    busy.value = false
  }
}

async function loadStatus() {
  status.value = (await get('/api/tokendance/status')).data
}

function pollAuthorization(attempts = 40) {
  if (!active || !attempts) return
  authTimer = setTimeout(async () => {
    try {
      await loadStatus()
      if (status.value.authorized) {
        message.value = ''
        if (canReview.value) await loadPricing()
        return
      }
    } catch {
      // A later poll can recover from a temporary loss of connectivity.
    }
    pollAuthorization(attempts - 1)
  }, 3000)
}

function authorize() {
  return runAction(async () => {
    clearTimeout(authTimer)
    const data = await post('/api/tokendance/auth-url', { key_name: '沙戈荒光伏智能巡检' })
    window.open(data.authorization_url, '_blank', 'noopener,noreferrer')
    messageType.value = 'info'
    message.value = '请在 TokenDance 授权页完成授权。'
    pollAuthorization()
  })
}

function refreshBalance() {
  return runAction(readBalance)
}

async function readBalance() {
  balance.value = (await get('/api/tokendance/balance')).data
}

function redeem() {
  const code = redeemCode.value.trim()
  if (!code) return
  return runAction(async () => {
    redeemReceipt.value = ''
    const receipt = await post('/api/tokendance/redeem', { code })
    redeemCode.value = ''
    redeemReceipt.value = receipt.credits == null ? '兑换成功' : `兑换成功，增加 ¥${formatMicros(receipt.credits)}`
    await readBalance()
  })
}

async function loadPricing() {
  if (pricingLoading.value) return
  pricingLoading.value = true
  pricingMessage.value = ''
  try {
    const { data } = await get('/api/tokendance/usage')
    latestUsage.value = data?.items?.[0] || null
    if (!latestUsage.value) pricingMessage.value = '最近一小时暂无用量记录。'
  } catch (error) {
    pricingMessage.value = `价格查询失败：${errorMessage(error)}`
  } finally {
    pricingLoading.value = false
  }
}

function forgetKey() {
  return runAction(async () => {
    await post('/api/tokendance/forget', {})
    clearTimeout(authTimer)
    discardReview()
    clearPreview()
    latestUsage.value = null
    balance.value = null
    redeemCode.value = ''
    redeemReceipt.value = ''
    pricingMessage.value = ''
    sessionStorage.removeItem(storageKey)
    sessionStorage.removeItem(storageKey + ':pending')
    historyRows.value = []
    status.value = { ...status.value, authorized: false }
  })
}

function clearPreview() {
  preview.value = null
  confirmed.value = false
}

function discardReview() {
  clearTimeout(paymentTimer)
  result.value = null
  payment.value = null
  paymentStatus.value = ''
  message.value = ''
}

function prepareReview() {
  if (awaitingPayment.value) return
  return runAction(async () => {
    discardReview()
    clearPreview()
    preview.value = await post('/api/tokendance/chat', {
      kind: kind.value, question: question.value, confirm_context: false,
    })
  })
}

function runReview() {
  if (!confirmed.value || !preview.value) return
  return runAction(async () => {
    result.value = await post('/api/tokendance/chat', {
      kind: kind.value, question: question.value, confirm_context: true,
      evidence_snapshot_sha256: preview.value.evidence_snapshot_sha256,
    })
    clearPreview()
    if (result.value.status === 'completed') await loadPricing()
  })
}

function createPayment() {
  if (!awaitingPayment.value || paymentActive.value || !amount.value) return
  return runAction(async () => {
    payment.value = await post('/api/tokendance/payment/session', {
      request_id: result.value.request_id, amount: amount.value,
    })
    paymentStatus.value = 'pending'
    schedulePaymentCheck()
  })
}

function schedulePaymentCheck() {
  clearTimeout(paymentTimer)
  if (active && paymentStatus.value === 'pending') paymentTimer = setTimeout(checkPayment, 3000)
}

async function checkPayment() {
  if (!paymentActive.value || checkingPayment.value) return
  clearTimeout(paymentTimer)
  checkingPayment.value = true
  const session = payment.value
  const request = { payment_session_id: session.payment_session_id }
  try {
    if (paymentStatus.value !== 'paid') {
      const state = await post('/api/tokendance/payment/status', request)
      if (payment.value !== session || !active) return
      paymentStatus.value = state.status
    }
    if (paymentStatus.value === 'paid') {
      const retry = await post('/api/tokendance/chat/retry', request)
      if (payment.value !== session) return
      result.value = retry
      message.value = ''
      if (result.value.status === 'completed') {
        if (active) await loadPricing()
      } else {
        payment.value = null
        paymentStatus.value = ''
      }
    }
  } catch (error) {
    messageType.value = 'warning'
    message.value = errorMessage(error)
  } finally {
    checkingPayment.value = false
    schedulePaymentCheck()
  }
}

function simulateRecharge() {
  if (demoStep.value !== 'insufficient') return
  demoStep.value = 'retrying'
  demoTimer = setTimeout(() => { demoStep.value = 'completed' }, 700)
}

function closeDemo() {
  clearTimeout(demoTimer)
  demoStep.value = ''
}

function stopPolling() {
  active = false
  clearTimeout(authTimer)
  clearTimeout(paymentTimer)
  closeDemo()
}

watch([result, payment, paymentStatus], () => {
  if (awaitingPayment.value) {
    sessionStorage.setItem(storageKey + ':pending', JSON.stringify({
      id: result.value.request_id, session: payment.value?.payment_session_id, state: paymentStatus.value,
    }))
  } else sessionStorage.removeItem(storageKey + ':pending')
})
onMounted(() => runAction(async () => {
  await loadStatus()
  const saved = JSON.parse(sessionStorage.getItem(storageKey + ':pending') || 'null')
  if (saved && status.value.pending_requests?.some(row => row.request_id === saved.id)) {
    result.value = { status: 'payment_required', request_id: saved.id }
    if (saved.session) {
      payment.value = { payment_session_id: saved.session }
      paymentStatus.value = saved.state
      schedulePaymentCheck()
    }
  }
  if (status.value.authorized && canReview.value) await loadPricing()
}))
onActivated(() => {
  active = true
  if (status.value) runAction(loadStatus)
  if (paymentStatus.value === 'pending') schedulePaymentCheck()
})
onDeactivated(stopPolling)
onBeforeUnmount(stopPolling)
</script>

<style scoped>
.td-panel { margin-bottom: var(--space-4); }
.td-stack { display: grid; gap: var(--space-3); }
.td-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.td-kind { width: 170px; }
.td-input { width: min(100%, 340px); }
.td-metric, .td-box { padding: 12px; border: 1px solid var(--border-lighter); border-radius: 8px; background: var(--bg-surface-2); }
.td-metric { display: grid; gap: 4px; min-width: 130px; }
.td-metric span { font-size: 12px; color: var(--text-secondary); }
.td-box > * + * { margin-top: 10px; }
.td-panel code, .td-hash, .td-box pre { overflow-wrap: anywhere; }
.td-box pre { max-height: 420px; overflow: auto; white-space: pre-wrap; line-height: 1.6; }
.td-box summary { cursor: pointer; }
</style>
