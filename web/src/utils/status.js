/** 业务状态文字 → 标签色型（el-tag type） */
const TYPES = {
  danger: ['活动', '紧急', 'fault', '失败', '需返工', '模拟故障', '异常', 'api_error', 'simulation_error', 'webhook_unauthorized'],
  warning: ['重要', 'warning', '待复核', '处理中', '待确认', '待接单', '待重试', '预警', '待网关确认', '待接入', '未配置', '未调用', '待分配'],
  success: ['已完成', '已送达', 'completed', '已关闭', '已恢复', '正常', '成功', '已同步'],
  info: ['飞行中', '执行中', '已转工单', '已确认', '已接单', '已到达', '已派发', '待派发'],
  primary: ['排队中']
}

export function statusType(status) {
  for (const [type, words] of Object.entries(TYPES)) {
    if (words.includes(status)) return type
  }
  return 'info'
}

/** 告警等级 → 标签色型 */
export const ALARM_LEVEL_TYPE = { 紧急: 'danger', 重要: 'warning', 提示: 'info' }

export const ROLE_META = {
  admin: { name: '管理员', type: 'danger' },
  operator: { name: '操作员', type: 'warning' },
  viewer: { name: '只读用户', type: 'info' },
  local: { name: '本机演示', type: 'success' }
}

/** 工单状态机：顺序即流转顺序 */
export const ORDER_STATUSES = ['待派发', '待接单', '已接单', '已到达', '处理中', '待复核', '已关闭']

/** 工单看板列：已接单 / 已到达 归入“处理中”列展示 */
export const KANBAN_COLUMNS = ['待派发', '待接单', '处理中', '待复核', '已关闭']

/** 按工单状态给出可执行的流转动作（与后端状态机一致） */
export function orderActions(order) {
  if (!order) return []
  switch (order.status) {
    case '待派发':
      return [{ action: 'dispatch', label: '派发给王建国', type: 'primary' }]
    case '待接单':
      return [{ action: 'accept', label: '人员接单', type: 'primary' }]
    case '已接单':
      return [{ action: 'arrive', label: '到达现场', type: 'primary' }]
    case '已到达':
      return [{ action: 'process', label: '开始处理', type: 'warning' }]
    case '处理中':
      return [
        { action: 'complete', label: '提交并申请复飞', type: 'success' },
        { action: 'complete', label: '模拟复飞不通过', type: 'info', extra: { verifyOutcome: 'fail' }, more: true }
      ]
    case '待复核':
      return order.verifyPassed ? [{ action: 'close', label: '验证通过，关闭工单', type: 'success' }] : []
    default:
      return []
  }
}

/** 处理后指标文案 */
export function metricsText(m) {
  if (!m) return ''
  if (m.normalizedCurrentBefore !== undefined) {
    if (m.prBefore == null) return `归一化电流 ${Math.round(m.normalizedCurrentBefore*100)}% → ${m.normalizedCurrentAfter == null ? '待复核' : Math.round(m.normalizedCurrentAfter*100)+'%'}`
    return `归一化电流 ${Math.round((m.normalizedCurrentBefore || 0) * 100)}%→${Math.round((m.normalizedCurrentAfter || 0) * 100)}%，PR ${m.prBefore}%→${m.prAfter}%`
  }
  return `电流 ${m.currentBefore}A→${m.currentAfter}A，温度 ${m.temperatureBefore}℃→${m.temperatureAfter}℃`
}

/** 复飞验证状态文案与色型 */
export function verifyState(order) {
  if (order.verifyPassed) return { text: '验证通过', type: 'success' }
  if (order.status === '处理中' && order.events?.some(e => e.action.includes('不通过'))) {
    return { text: '上次复飞未通过，待返工', type: 'danger' }
  }
  if (order.status === '待复核') return { text: '验证中', type: 'warning' }
  return { text: '待处理完成后发起', type: 'info' }
}

export const MISSION_TYPES = { inspect: '巡检', verify: '复飞验证', clean: '清洁', robot: '机器人' }
