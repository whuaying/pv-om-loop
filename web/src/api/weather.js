import { get, post } from '@/utils/request'

/** 气象实况、EC 预报、预警与作业窗口（约 60s 轮询，勿高频调用） */
export function getWeatherSeries() {
  return get('/api/weather/series')
}

/** body: { action:'inject', kind, hours }；仅模拟气象站模式可用 */
export function injectWeather(kind, hours = 2) {
  return post('/api/sim/weather', { action: 'inject', kind, hours })
}

/** 清除全部注入的气象过程 */
export function clearWeatherProcess() {
  return post('/api/sim/weather', { action: 'clear' })
}

/** 区域空气质量/沙尘辅助（Open-Meteo Air Quality，可回退内置样例） */
export function getAirQuality(refresh = false) {
  return get(refresh ? '/api/air-quality?refresh=1' : '/api/air-quality')
}

/** NASA POWER 2015–2024 月度气候态历史基线（免 Key；失败回退离线快照，refresh=1 强制联网） */
export function getPowerBaseline(refresh = false) {
  return get(refresh ? '/api/power-baseline?refresh=1' : '/api/power-baseline')
}

/** 官方参考数据表：电价目录与碳因子（含来源、生效期、哈希与复核状态） */
export function getReferenceData() {
  return get('/api/reference-data')
}

/** 管理员/本机身份复核资料或补录经凭证核验的电量基线 */
export function reviewReferenceData(payload) {
  return post('/api/reference-data/review', payload)
}

/** 国内可选 Key 服务：和风天气 / 天地图 / 高德天气（未配置 Key 自动回退内置样例） */
export function getCnServices(refresh = false) {
  return get(refresh ? '/api/cn-services?refresh=1' : '/api/cn-services')
}

/** CDSE OAuth/S3 配置与令牌健康摘要；refresh=1 时在线换取短时令牌，不回显密钥 */
export function getCdseHealth(refresh = false) {
  return get(refresh ? '/api/cdse/health?refresh=1' : '/api/cdse/health')
}
