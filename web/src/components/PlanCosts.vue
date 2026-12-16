<template>
  <pv-panel-card title="同场对照 · 巡检预算" v-if="plan?.comparison?.length">
    <el-table :data="rows">
      <el-table-column prop="mode" label="策略" min-width="115"/>
      <el-table-column label="计划覆盖" min-width="140"><template #default="{row}">{{ plan.required.length-row.missed.length }} / {{ plan.required.length }}<br>{{row.missed.length?'未覆盖 '+row.missed.join('、'):'全区计划'}}</template></el-table-column>
      <el-table-column label="地面任务" min-width="155"><template #default="{row}">{{row.ground.join('、')||'—'}}</template></el-table-column>
      <el-table-column prop="hours" label="人时" min-width="72"/>
      <el-table-column prop="km" label="车程 km" min-width="95"/>
      <el-table-column prop="flights" label="架次" width="65"/>
      <el-table-column prop="minutes" label="飞行分钟" min-width="92"/>
      <el-table-column prop="elapsed" label="历时分钟" min-width="96"/>
      <el-table-column label="预算 / 元" min-width="120"><template #default="{row}">{{row.missed.length?'不可比':row.cost}}</template></el-table-column>
    </el-table>
    <p class="pv-note">模拟费率 · 人时 {{rates[0]}} 元，车程 {{rates[1]}} 元/km，每架次 {{rates[2]}} 元，飞行 {{rates[3]}} 元/分钟。地面两人每区半小时，往返按直角路线、车速 20 km/h，绕行每区增加 1.84 km；空中按一名监控员。协同方案优先空查告警区、地面检查其余区，封路时改为空查。计划覆盖不证明检出质量。</p>
  </pv-panel-card>
</template>
<script setup>
const props=defineProps({plan:Object,rates:{type:Array,default:()=>[50,2,30,1]}})
const rows=computed(()=>props.plan.comparison.map(x=>({...x,cost:(x.hours*props.rates[0]+x.km*props.rates[1]+x.flights*props.rates[2]+x.minutes*props.rates[3]).toFixed(2)})))
</script>
