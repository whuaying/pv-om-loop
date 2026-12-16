/** 数据接入：遥测诊断回放的合成样例，格式与 POST /api/webhooks/telemetry 一致 */

/**
 * 生成样例。lowSun 为 true 时携带低辐照（180 W/m²）字段，
 * 用于演示按辐照归一化：比值判据不随天气改变，绝对下限按辐照折算。
 */
export function pilotSample(opts = {}) {
  const { lowSun = false } = opts
  const weather = lowSun ? { irradiance: 180, moduleTemp: 4 } : { irradiance: 850, moduleTemp: 46 }
  const addWeather = row => ({ ...row, ...weather })
  return {
    asset: '演示 / A03-S11',
    samples: [8, 8, 8, 0.3, 0.4, 0.3, null, 5, 5, 5].map((current, i) => addWeather({
      ts: new Date(Date.UTC(2026, 11, 15, 3, 0, i * 3)).toISOString(),
      current,
      peers: i < 7 ? [8.1, 8.2, 8] : [5.2, 5.3, 5.1],
      cleanCurrent: 8.1
    }))
  }
}

/** 页面展示用的接口格式示例 */
export function pilotExample() {
  const sample = pilotSample()
  return { ...sample, samples: sample.samples.slice(0, 1) }
}
