<template>
  <pv-panel-card title="同场对照 · 巡检预算" v-if="plan?.comparison?.length">
    <el-table :data="rows">
      <el-table-column prop="mode" label="策略" min-width="115"/>
      <el-table-column label="计划覆盖" min-width="140"><template #default="{row}">{{ (row.workAreas?.length ?? (plan.required.length-row.missed.length)) }} / {{ plan.required.length }}<br>{{row.missed.length?'未覆盖 '+row.missed.join('、'):'全区计划'}}</template></el-table-column>
      <el-table-column label="地面任务" min-width="155"><template #default="{row}">{{row.ground.join('、')||'—'}}</template></el-table-column>
      <el-table-column prop="hours" label="人时" min-width="72"/>
      <el-table-column prop="km" label="车程 km" min-width="95"/>
      <el-table-column prop="flights" label="架次" width="65"/>
      <el-table-column prop="minutes" label="飞行分钟" min-width="92"/>
      <el-table-column prop="elapsed" label="历时分钟" min-width="96"/>
      <el-table-column label="变化临界点" min-width="130"><template #default="{row}">{{thresholdText(row)}}</template></el-table-column>
      <el-table-column label="可行性 / 预算" min-width="150"><template #default="{row}">{{row.feasible===false?'不可行':row.missed.length||row.qualityComparable===false?'不可比':row.cost+' 元'}}</template></el-table-column>
    </el-table>
    <div v-if="recommendation" class="pv-proof">最低可行预算：{{ recommendation.mode }} · {{ recommendation.cost }} 元；次优差额 {{ recommendation.gap }} 元。{{recommendation.reason}}</div>
    <p class="pv-note">模拟费率 · 人时 {{rates[0]}} 元，车程 {{rates[1]}} 元/km，每架次 {{rates[2]}} 元，飞行 {{rates[3]}} 元/分钟。地面两人每区半小时，往返按直角路线、车速 20 km/h，绕行每区增加 1.84 km；空中按一名监控员。协同方案优先空查告警区、地面检查其余区，封路时改为空查。计划覆盖不证明检出质量。</p>
  </pv-panel-card>
</template>
<script setup>
const props=defineProps({plan:Object,rates:{type:Array,default:()=>[50,2,30,1]}})
const rows=computed(()=>props.plan.comparison.map(x=>({...x,cost:Number((x.hours*props.rates[0]+x.km*props.rates[1]+x.flights*props.rates[2]+x.minutes*props.rates[3]).toFixed(2))})))
const recommendation=computed(()=>{
  const eligible=rows.value.filter(x=>x.feasible!==false&&!x.missed.length&&x.qualityComparable!==false)
  if(!eligible.length)return null
  const ordered=[...eligible].sort((a,b)=>a.cost-b.cost)
  const best=ordered[0], next=ordered[1]
  const limits=[...props.plan.comparison].some(x=>x.pending?.length||x.qualityComparable===false)
  return {mode:best.mode,cost:best.cost,gap:next?Number((next.cost-best.cost).toFixed(2)):0,
    reason:limits?'所有方案采用相同应检范围和模拟规则；存在不可达任务，节省率不计算。':'所有方案采用相同应检范围和模拟规则。'}
})
function thresholdText(row){
  if(!row.feasible || row.missed.length || row.qualityComparable===false)return '不可比较'
  const other=rows.value.filter(x=>x!==row&&x.feasible!==false&&!x.missed.length).sort((a,b)=>Math.abs(a.cost-row.cost)-Math.abs(b.cost-row.cost))[0]
  if(!other)return '单一可行方案'
  return `${other.mode} 当前差 ${Math.abs(other.cost-row.cost).toFixed(2)} 元`
}
</script>
