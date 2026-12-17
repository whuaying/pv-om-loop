<template>
  <div class="app-container pv-page">
    <pv-page-header
      more-permission="sim:trigger"
      title="SCADA / PMS / EAM / 设备云集成中心"
      description="当前使用内置适配器模拟数据交换；真实项目按协议驱动、字段映射、鉴权和 Webhook 替换，不改变前端闭环。"
    >
      <template #actions>
        <el-button v-hasPermi="['integration:sync']" type="primary" @click="station.syncAll()">全部连通性检查</el-button>
      </template>
      <template #more>
        <el-button v-hasPermi="['sim:trigger']" @click="station.trigger('fuse')">产生外部告警</el-button>
      </template>
    </pv-page-header>

    <div class="pv-strip">
      <b>集成通道 {{ connectors.length }} 个</b>
      <span>模拟故障 {{ outageCount }} 个</span>
      <span>待同步 {{ pendingCount }} 条</span>
    </div>

    <!-- 通道卡片：模拟故障的通道排前面 -->
    <div class="pv-grid connector-grid">
      <pv-panel-card v-for="c in connectors" :key="c.id" class="pv-col-4">
        <div class="conn-head">
          <b>{{ c.name }}</b>
          <el-tag size="small" effect="light" :type="connType(c)">{{ c.lastStatus || c.status }}</el-tag>
        </div>
        <div class="pv-note conn-sub">{{ c.system }} · {{ c.direction }}</div>
        <div class="pv-kv conn-kv">
          <div class="pv-kv-key">端点</div>
          <div class="pv-mono">{{ c.endpoint }}</div>
          <div class="pv-kv-key">对象</div>
          <div>{{ c.objects }}</div>
          <div class="pv-kv-key">最近同步</div>
          <div>{{ c.lastSync || '—' }}</div>
        </div>
        <div class="conn-actions">
          <el-button v-hasPermi="['integration:sync']" size="small" @click="station.syncConnector(c.id)">测试/同步</el-button>
          <el-button v-hasPermi="['integration:failure']" size="small" plain @click="station.toggleOutage(c.id, !c.simulateOutage)">
            {{ c.simulateOutage ? '恢复' : '模拟超时' }}
          </el-button>
        </div>
      </pv-panel-card>
    </div>

    <div class="pv-grid bottom-grid">
      <!-- 字段与协议映射 + 对外 Webhook -->
      <pv-panel-card class="pv-col-8" title="字段与协议映射" flush>
        <el-table :data="station.mappings" size="small">
          <el-table-column prop="source" label="演示数据" min-width="120" />
          <el-table-column prop="target" label="外部系统对象" min-width="150" />
          <el-table-column prop="protocol" label="协议·接口" min-width="180" />
          <el-table-column prop="frequency" label="频率" width="110" />
        </el-table>
        <div class="webhook-block">
          <h4 class="webhook-title">对外 Webhook</h4>
          <div class="api-box pv-note">
            <div><b>SCADA/PMS 告警推送</b></div>
            <code class="pv-mono">POST /api/webhooks/scada-alarm</code>
            <p>Body 示例：{"eventId":"EXT-001","scenario":"fuse"}；配置 PVOM_WEBHOOK_SECRET 后启用 HMAC 签名，eventId 自动幂等。</p>
            <div class="webhook-gap"><b>EAM 状态回调</b></div>
            <code class="pv-mono">POST /api/webhooks/eam-callback</code>
            <p>Body 示例：{"eventId":"EAM-EVT-001","woCode":"WO-...","status":"DISPATCHED"}。</p>
          </div>
        </div>
      </pv-panel-card>

      <!-- 集成同步日志 -->
      <pv-panel-card class="pv-col-4" title="集成同步日志" flush>
        <div v-if="logs.length" class="log-list">
          <div v-for="(l, i) in logs" :key="i + (l.ts || '')" class="log-item">
            <div class="log-head">
              <el-tag size="small" effect="light" :type="l.direction === '入站' ? 'info' : 'success'">{{ l.direction }}</el-tag>
              <b class="log-connector">{{ l.connectorName || l.connector }}</b>
              <time class="log-time">{{ l.ts }}</time>
            </div>
            <div class="pv-note log-meta"><b>{{ l.action }}</b> · {{ l.summary }}</div>
            <div v-if="l.externalId" class="pv-mono log-ext">外部单号：{{ l.externalId }} · {{ l.latencyMs || 0 }}ms</div>
          </div>
        </div>
        <app-empty-state v-else text="暂无同步记录" />
      </pv-panel-card>
    </div>

    <!-- 可靠消息箱 / Outbox 重试 -->
    <pv-panel-card class="outbox-card" title="可靠消息箱 / Outbox 重试" tag="模拟外部系统超时、失败重试与幂等键" flush>
      <el-table :data="outboxRows" size="small" empty-text="暂无出站消息，执行工单流转后生成">
        <el-table-column prop="ts" label="时间" width="160" show-overflow-tooltip />
        <el-table-column prop="connector" label="通道" min-width="120" />
        <el-table-column prop="action" label="动作" min-width="110" />
        <el-table-column label="幂等/外部键" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="pv-mono">{{ row.idempotencyKey || row.externalId || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="attempts" label="尝试" width="70" align="center" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <pv-status-tag :status="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90" align="center">
          <template #default="{ row }">
            <el-button v-if="row.status === '待重试'" v-hasPermi="['integration:sync']" type="primary" size="small" @click="station.retryOutbox(row.id)">
              重试
            </el-button>
            <span v-else>—</span>
          </template>
        </el-table-column>
      </el-table>
    </pv-panel-card>
  </div>
</template>

<script setup name="Integrations">
import useStationStore from '@/store/modules/station'

const station = useStationStore()

/** 通道排序与旧版一致：模拟故障的通道排在前面便于优先处理 */
const connectors = computed(() => [...station.connectors].sort((a, b) => Number(b.simulateOutage) - Number(a.simulateOutage)))
const outageCount = computed(() => connectors.value.filter(c => c.simulateOutage).length)
const pendingCount = computed(() => station.outbox.filter(m => m.status !== '已送达').length)

/** 前 12 条全量展示，其余只展示未送达的 */
const outboxRows = computed(() => station.outbox.filter((m, i) => i < 12 || m.status !== '已送达'))
const logs = computed(() => station.integrationLogs.slice(0, 30))

/** 状态色型：模拟故障/失败 → danger；成功 → success；待接入/未配置 → warning；其余 info */
function connType(c) {
  if (c.simulateOutage || c.lastStatus === '失败') return 'danger'
  if (c.lastStatus === '成功') return 'success'
  if (c.lastStatus === '待接入' || c.lastStatus === '未配置') return 'warning'
  return 'info'
}
</script>

<style lang="scss" scoped>
.connector-grid {
  margin-bottom: var(--space-4);
}

.conn-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--pv-size);

  b {
    color: var(--text-primary);
  }
}

.conn-sub {
  margin-top: var(--space-2);
}

.conn-kv {
  margin-top: var(--space-2);
}

.conn-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-3);

  .el-button + .el-button {
    margin-left: 0;
  }
}

.bottom-grid {
  margin-bottom: var(--space-4);
}

/* ---------- 对外 Webhook ---------- */
.webhook-block {
  padding: var(--space-3) var(--space-5) var(--space-4);
}

.webhook-title {
  margin: 0 0 var(--space-2);
  font-size: var(--pv-size);
  font-weight: 600;
  color: var(--text-primary);
}

.api-box {
  padding: var(--space-3);
  border: 1px dashed var(--pv-accent);
  border-radius: var(--radius-md);
  background: var(--pv-info-bg);

  code {
    display: block;
    margin: var(--space-1) 0;
    color: var(--pv-accent);
  }

  p {
    margin: 0;
  }
}

.webhook-gap {
  margin-top: var(--space-3);
}

/* ---------- 集成同步日志 ---------- */
.log-list {
  max-height: 560px;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-5) var(--space-4);
}

.log-item {
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  background: var(--bg-surface-2);
}

.log-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  font-size: var(--pv-small);

  .log-connector {
    color: var(--text-primary);
  }

  .log-time {
    margin-left: auto;
    color: var(--text-secondary);
    font-size: var(--text-xs);
  }
}

.log-meta {
  margin-top: var(--space-1);

  b {
    color: var(--text-primary);
  }
}

.log-ext {
  margin-top: var(--space-1);
  color: var(--text-secondary);
}
</style>
