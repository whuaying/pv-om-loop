import { get } from '@/utils/request'

/** 日级运行历史：发电量、实时 PR、气象日汇总与告警统计（GET /api/history/daily） */
export function getDailyHistory(days = 30) {
  return get(`/api/history/daily?days=${days}`)
}
