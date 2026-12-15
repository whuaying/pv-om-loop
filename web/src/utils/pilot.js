/** 数据接入：遥测诊断回放的合成样例，格式与 POST /api/webhooks/telemetry 一致 */

export function pilotSample() {
  return {
    asset: '演示 / A03-S11',
    samples: [8, 8, 8, 0.3, 0.4, 0.3, null, 5, 5, 5].map((current, i) => ({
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
