// 跨 Node 20/22 的前端逻辑测试入口：
// Node 20 的 node --test 不展开 glob（"test/**/*.test.mjs" 会报 Could not find），
// Node 22 的 node --test 又不接受目录参数，因此这里显式展开 test/*.test.mjs 后传给 node --test。
import { readdirSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const testDir = join(webRoot, 'test')
const files = readdirSync(testDir)
  .filter((name) => name.endsWith('.test.mjs'))
  .sort()
  .map((name) => join('test', name))

if (!files.length) {
  console.error('No *.test.mjs files found under test/')
  process.exit(1)
}

const result = spawnSync(process.execPath, ['--test', ...files], { cwd: webRoot, stdio: 'inherit' })
process.exit(result.status ?? 1)