<template>
  <pv-panel-card title="空天地多源融合诊断" :tag="changed ? '本次试算' : '全站配置'">
    <div class="fusion" v-if="cfg">
      <div class="tools">
        <el-radio-group v-if="active.length" v-model="kind" aria-label="诊断对象">
          <el-radio-button v-for="a in active" :key="a.id" :value="a.scenario">{{a.location}}</el-radio-button>
        </el-radio-group>
        <span v-if="!alarm" class="pv-note">暂无活动样本；可在右上角“模拟样本”注入后再判读。</span>
        <el-button v-if="alarm && user.can('mission:create')" :disabled="running" @click="station.createMission('inspect',kind==='fuse'?station.targetArray:'A05-A06')">{{running?'巡检中':'巡检补证'}}</el-button>
      </div>
      <div v-if="result" class="verdict" :class="{review:result.verdict==='review'}" aria-live="polite">
        <div><strong>{{result.title}}</strong>　{{result.reason}}</div>
        <span>{{result.direct}} 路判读 · {{result.independentDirect ?? result.direct}} 份独立凭据<span v-if="result.duplicateCount"> · {{result.duplicateCount}} 路引用重复凭据</span> · {{result.used.length-result.direct}} 路辅助信息 · {{result.ts}}</span>
        <el-button v-if="user.can('defect:confirm') && result.verdict===kind && !archived" :disabled="busy || changed" type="primary" @click="archive">归档为待确认缺陷</el-button>
      </div>
      <details v-if="result" class="pv-fold">
        <summary>判读明细 <small>{{ result.used.length }} 路参与</small></summary>
        <div class="details">
          <div v-for="row in result.rows.filter(r=>r.status!=='已停用')" :key="row.id">
            <b>{{row.name}}</b> {{row.detail}}<el-tag v-if="row.independent===false" size="small" type="warning">重复凭据 · 与 {{cfg.sources[row.duplicateOf] || row.duplicateOf}} 相同</el-tag>
          </div>
          <div v-if="!enabled.length" class="pv-note">所有数据源均已停用。</div>
        </div>
      </details>
      <details class="pv-fold">
        <summary>数据源设置 <small>已启用 {{ enabled.length }}/{{ Object.keys(cfg.sources).length }}{{ changed ? ' · 试算未保存' : '' }}</small></summary>
        <div class="tools">
          <el-button text @click="enabled = Object.keys(cfg.sources)">全部启用</el-button>
          <el-button text @click="enabled = ['electric']">仅电流</el-button>
          <el-button text @click="enabled = []">全部停用</el-button>
          <el-button @click="load">重新载入</el-button>
          <el-button v-if="manage" type="primary" :disabled="!changed || busy" @click="save(cfg.extra)">保存全站配置</el-button>
        </div>
        <div class="sources">
          <div v-for="(name,key) in cfg.sources" :key="key" class="source" :class="{off:!enabled.includes(key)}">
            <div class="source-top">
              <b>{{name}}</b>
              <el-switch :aria-label="name" :model-value="enabled.includes(key)" @change="on=>toggle(key,on)" />
            </div>
            <div class="status">{{stateOf(key)}}</div>
          </div>
        </div>
        <div class="pv-note">开关即时试算，仅保存后影响后续自动诊断。历史缺陷保留原始证据。可见光、红外与 IV 样例在巡检完成后可用，天气、遥感和热异常只作辅助。停用不影响原始告警、飞行安全检查或验收。</div>
      </details>
      <details v-if="manage || (!user.isReadOnly && Object.keys(cfg.extra).length)" class="pv-fold">
        <summary>扩展数据源与判读登记</summary>
        <div class="tools" v-if="manage">
          <el-input v-model="name" maxlength="24" placeholder="来源名称，如人工巡检" />
          <el-button :disabled="busy || !name.trim() || changed" @click="add">添加并启用</el-button>
          <span class="pv-note">先保存开关再添加。扩展源按告警接收判读结果，可随时停用。</span>
        </div>
        <div v-if="manage && Object.keys(cfg.extra).length" class="tools">
          <el-popconfirm v-for="(label,key) in cfg.extra" :key="key" title="清除该来源未归档的判读？历史缺陷保留。" confirm-button-text="移除" cancel-button-text="取消" @confirm="removeSource(key)">
            <template #reference><el-button plain type="danger" :disabled="changed || busy">移除 {{label}}</el-button></template>
          </el-popconfirm>
        </div>
        <div v-if="alarm && Object.keys(cfg.extra).length" class="tools">
          <el-select v-model="source" placeholder="选择扩展来源">
            <el-option v-for="(label,key) in cfg.extra" :key="key" :value="key" :label="label" :disabled="!cfg.enabled.includes(key)" />
          </el-select>
          <el-select v-model="signal" placeholder="判读结果">
            <el-option v-for="(label,key) in signals" :key="key" :label="label" :value="key" />
          </el-select>
          <el-input v-model="reference" placeholder="证据编号或记录号" maxlength="120" />
          <el-input v-model="originalEvidenceId" placeholder="原始观测 ID（同凭据跨来源请保持一致）" maxlength="120" />
          <el-input v-model="observedAt" placeholder="采集时间 / 批次时间（可留空）" maxlength="64" />
          <el-select v-model="quality" placeholder="资料质量"><el-option label="未评估" value="未评估"/><el-option label="合格" value="合格"/><el-option label="待复核" value="待复核"/><el-option label="失效" value="失效"/></el-select>
          <el-button :disabled="busy || !source || !reference.trim() || !signal || changed || !enabled.includes(source)" @click="record">登记本告警证据</el-button>
        </div>
      </details>
    </div>
    <el-alert v-if="error" type="warning" :title="error" :closable="false"><el-button @click="load">重新载入</el-button></el-alert>
  </pv-panel-card>
</template>

<script setup>
import {get,post,errorMessage} from '@/utils/request'
import useStationStore from '@/store/modules/station'
import useUserStore from '@/store/modules/user'
import { ElMessage } from 'element-plus'
const station=useStationStore(), user=useUserStore()
const cfg=ref(null), enabled=ref([]), result=ref(null), kind=ref(''), error=ref(''), busy=ref(false)
const source=ref(''), signal=ref(''), reference=ref(''), name=ref(''), originalEvidenceId=ref(''), observedAt=ref(''), quality=ref('未评估')
const signals={fuse:'断路或接触异常',dust:'积灰或遮挡',normal:'未发现异常',review:'无法判定'}
const manage=computed(()=>['local','admin'].includes(user.role))
const active=computed(()=>station.activeAlarms.filter(a=>['dust','fuse'].includes(a.scenario) && station.scenario[a.scenario]))
const alarm=computed(()=>active.value.find(a=>a.scenario===kind.value))
const changed=computed(()=>cfg.value && Object.keys(cfg.value.sources).some(k=>enabled.value.includes(k)!==cfg.value.enabled.includes(k)))
const archived=computed(()=>station.defects.some(d=>d.alarmId===alarm.value?.id))
const running=computed(()=>station.missions.some(m=>m.alarmId===alarm.value?.id && m.type==='inspect' && m.status!=='completed'))
const mission=computed(()=>station.missions.find(m=>m.alarmId===alarm.value?.id && m.type==='inspect' && m.status==='completed')?.id)
watch(()=>active.value.map(a=>a.id).join(','),()=>{if(!alarm.value)kind.value=active.value[0]?.scenario||''},{immediate:true})
watch(()=>alarm.value?.id,()=>{signal.value='';reference.value=''})
function stateOf(key){
  if(!enabled.value.includes(key))return '已停用'
  return result.value?.rows.find(r=>r.id===key)?.status || (alarm.value?'待试算':'已启用')
}
function toggle(key,on){enabled.value=on?[...enabled.value,key]:enabled.value.filter(x=>x!==key)}
let seq=0
async function preview(){
  const id=++seq
  result.value=null
  if(!alarm.value || !cfg.value)return
  error.value=''
  try{
    const data=await post('/api/v1/fusion/preview',{kind:kind.value,alarmId:alarm.value.id,revision:cfg.value.revision,enabled:enabled.value})
    if(seq===id)result.value=data
  }catch(e){if(seq===id)error.value=errorMessage(e)}
}
watch([enabled,()=>alarm.value?.id,mission,()=>station.assetBook?.revision,()=>station.scenario.dirty?.join(',')],preview)
async function run(fn){
  if(busy.value)return
  busy.value=true
  error.value=''
  try{await fn()}catch(e){error.value=errorMessage(e)}finally{busy.value=false}
}
function apply(data){cfg.value=data;enabled.value=[...data.enabled]}
function load(){run(async()=>apply((await get('/api/v1/fusion')).data))}
function save(extra,ids=enabled.value){
  run(async()=>{
    apply(await post('/api/system/fusion',{extra,enabled:ids,revision:cfg.value.revision}))
    name.value=''
    ElMessage.success('已保存，后续诊断使用新配置')
  })
}
function add(){
  const key='ext_s'+Date.now()
  save({...cfg.value.extra,[key]:name.value.trim()},[...enabled.value,key])
}
function removeSource(key){
  const extra={...cfg.value.extra}
  delete extra[key]
  source.value=''
  save(extra,enabled.value.filter(k=>k!==key))
}
function archive(){
  run(async()=>{
    const data=await post('/api/v1/fusion/archive',{kind:kind.value,alarmId:alarm.value.id,revision:cfg.value.revision,rows:result.value.rows,areas:result.value.areas})
    await station.refresh()
    station.selectDefect(data.id)
    ElMessage.success('诊断证据已归档，请人工确认')
  })
}
function record(){
  run(async()=>{
    await post('/api/v1/fusion/record',{kind:kind.value,alarmId:alarm.value.id,source:source.value,signal:signal.value,reference:reference.value,originalEvidenceId:originalEvidenceId.value||reference.value,observedAt:observedAt.value||new Date().toISOString(),quality:quality.value,scopeIds:alarm.value.scopes||[]})
    reference.value=''
    originalEvidenceId.value=''
    observedAt.value=''
    await preview()
  })
}
onMounted(load)
</script>

<style scoped>
.fusion{display:flex;flex-wrap:wrap;gap:0 var(--space-4);min-width:0}
.fusion > .tools,.fusion > .verdict{flex-basis:100%;min-width:0;margin-bottom:var(--space-3)}
.fusion > .tools{justify-content:space-between}
.fusion > .pv-fold{flex:1 1 15rem;min-width:0}
.fusion > .pv-fold[open]{flex-basis:100%;padding-bottom:var(--space-3)}
.tools,.source-top,.verdict{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.tools :deep(.el-button){margin:0}
.tools :deep(.el-input),.tools :deep(.el-select){width:210px;max-width:100%}
.sources{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(145px,100%),1fr));gap:10px;margin-block:var(--space-3)}
.source{padding:10px 14px;background:var(--pv-accent-bg);border:1px solid var(--border-lighter);border-radius:9px;overflow-wrap:anywhere}
.source-top,.verdict{justify-content:space-between}
.off{background:var(--bg-hover);color:var(--text-secondary)}
.status{font-size:14px}
.verdict{padding:14px;background:var(--pv-accent-bg);border-left:4px solid var(--pv-accent);overflow-wrap:anywhere}
.review{border-color:var(--el-color-warning)}
strong{font-size:18px}
.details{display:grid;gap:6px;line-height:1.6;overflow-wrap:anywhere}
.details b{margin-right:10px}
details .tools{margin-top:var(--space-3)}
</style>
