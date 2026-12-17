<template>
  <div class="flight-strip" v-if="flights.length || waiting.length">
    <b>{{station.offline?'离线快照':'六方阵模拟'}}</b>
    <span v-for="f in flights" :key="f.mission.id" :title="f.mission.id">
      {{f.droneId}} · {{f.mission.target}}　{{f.phase}} {{Math.round(f.progress)}}%　E {{Math.round(f.enu[0])}} / N {{Math.round(f.enu[1])}} m
    </span>
    <span v-for="m in waiting" :key="m.id">{{m.droneId}} · {{m.target}}　{{m.weatherHold?'气象暂缓':'排队中'}}</span>
    <el-button link type="primary" @click="router.push('/inspection/gis')">场区定位</el-button>
    <el-button link type="primary" @click="router.push('/inspection/scene')">三维跟踪</el-button>
  </div>
</template>
<script setup>
import useStationStore from '@/store/modules/station'
import { getContext } from '@/api/v1'
import { missionFlights } from '@/scene/mission'
const station=useStationStore(),router=useRouter(),site=ref()
const waiting=computed(()=>station.missions.filter(m=>m.status==='排队中'&&m.droneId))
const flights=computed(()=>missionFlights(station.displayMissions,site.value))
onMounted(async()=>{try{site.value=(await getContext()).data?.site}catch{site.value=null}})
</script>
<style scoped>
.flight-strip{display:flex;align-items:center;gap:8px 16px;flex-wrap:wrap;background:var(--bg-surface);border-left:3px solid var(--color-primary);padding:10px 14px;border-radius:6px;font-size:14px;font-variant-numeric:tabular-nums;margin-bottom:12px}
</style>
