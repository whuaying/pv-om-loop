// 单文件 SFC 语法与 import 检查（不产出文件，可并行运行）。
// 用法：node scripts/check-sfc.mjs src/views/xxx.vue [...]
// 完整构建请用 npm run build。
import fs from 'node:fs'
import path from 'node:path'
import { parse, compileScript, compileTemplate } from '@vue/compiler-sfc'

const root = process.cwd()
const EXT = ['', '.js', '.vue', '.json', '.scss', '.css', '/index.js', '/index.vue', '.svg', '.jpg', '.png']

function resolves(spec, fromFile) {
  if (!spec.startsWith('.') && !spec.startsWith('@/')) return true // 第三方包或 virtual 模块
  const base = spec.startsWith('@/') ? path.join(root, 'src', spec.slice(2)) : path.resolve(path.dirname(fromFile), spec)
  return EXT.some(ext => fs.existsSync(base + ext))
}

let failed = 0
for (const file of process.argv.slice(2)) {
  const abs = path.resolve(root, file)
  if (!fs.existsSync(abs)) {
    console.log('MISSING', file)
    failed++
    continue
  }
  const source = fs.readFileSync(abs, 'utf8')
  const problems = []
  const { descriptor, errors } = parse(source, { filename: file })
  problems.push(...errors.map(e => e.message))

  let bindings
  if (descriptor.scriptSetup || descriptor.script) {
    try {
      const out = compileScript(descriptor, { id: 'check' })
      bindings = out.bindings
      const code = descriptor.scriptSetup?.content + '\n' + (descriptor.script?.content || '')
      for (const m of code.matchAll(/(?:from|import)\s+['"]([^'"]+)['"]/g)) {
        if (!resolves(m[1], abs)) problems.push(`无法解析 import：${m[1]}`)
      }
    } catch (e) {
      problems.push('script: ' + e.message)
    }
  }
  if (descriptor.template) {
    const r = compileTemplate({
      source: descriptor.template.content,
      filename: file,
      id: 'check',
      compilerOptions: { bindingMetadata: bindings }
    })
    problems.push(...r.errors.map(e => e.message || String(e)))
  }
  // 仅页面组件要求 name（页签 keep-alive 依赖 name 与路由 name 一致）；登录 / 跳转 / 错误页不参与缓存
  const cached = /[/\\]src[/\\]views[/\\]/.test(abs) && !/[/\\]views[/\\](login\.vue|redirect|error)([/\\.]|$)/.test(abs)
  const name = descriptor.scriptSetup?.attrs?.name
  if (cached && descriptor.scriptSetup && !name) problems.push('<script setup> 缺少 name（keep-alive 依赖 name 与路由 name 一致）')

  if (problems.length) {
    failed++
    console.log('FAIL', file)
    problems.forEach(p => console.log('   -', p))
  } else {
    console.log('ok  ', file)
  }
}
process.exit(failed ? 1 : 0)
