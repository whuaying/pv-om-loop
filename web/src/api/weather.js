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
