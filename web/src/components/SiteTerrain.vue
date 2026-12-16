<template>
  <div class="terrain-panel">
    <div>
      <svg :viewBox="bounds" role="img" aria-label="场地高程网格轴测图">
        <polygon v-for="(f,i) in mesh" :key="i" :points="f.points" :fill="f.color" stroke="#b99b67" stroke-width=".7"/>
        <g v-for="a in context.site.arrays" :key="a.id">
          <polygon :points="panel(a)" fill="#27557d" stroke="#91c6ed"/>
          <text :x="xy(a.center)[0]" :y="xy(a.center)[1]+5" text-anchor="middle" fill="white" font-size="16">{{a.id}}</text>
        </g>
      </svg>
      <div class="pv-note">地形轴测 · 高程显示倍率 {{scale}}×（不影响调度）</div>
      <el-slider v-model="scale" :min="1" :max="10" aria-label="高程显示倍率"/>
    </div>
    <div>
      <p>地形 {{context.terrain.source}} · 遥感 {{context.remote?.source||'无'}} · {{context.remote?.observedAt||'缺采集时间'}}</p>
      <el-table :data="stats" size="small">
        <el-table-column label="方阵" prop="id"/>
        <el-table-column label="NDVI" prop="ndvi"/>
        <el-table-column label="有效像元" prop="valid"/>
        <el-table-column label="建议" prop="review"/>
      </el-table>
      <p class="pv-note">按方阵编号关联，植被指数仅辅助筛查。未做现场配准或飞行净空验证。</p>
    </div>
  </div>
</template>
<script setup>
const props=defineProps({context:Object})
const scale=ref(4)
const t=computed(()=>props.context.terrain)
const stats=computed(()=>props.context.site.arrays.map(a=>{
  const f=props.context.remote?.geoJson.features.find(x=>x.properties.arrayId===a.id)?.properties
  return {id:a.id,ndvi:f?.ndvi??'—',valid:Number.isFinite(f?.validFraction)?Math.round(100*f.validFraction)+'%':'—',review:f?.review?'复核':'—'}
}))
function project(x,y,z){return [x*.86+y*.46,x*.25-y*.56-z*scale.value]}
function xy([x,y]){
 const {originXY:[west,south],stepM,heightsM:h}=t.value
 const u=Math.max(0,Math.min((x-west)/stepM,h[0].length-1)),v=Math.max(0,Math.min((y-south)/stepM,h.length-1))
 const i=Math.min(Math.floor(u),h[0].length-2),j=Math.min(Math.floor(v),h.length-2)
 const lerp=row=>row[i]+(u-i)*(row[i+1]-row[i])
 return project(x,y,lerp(h[j])*(1-v+j)+lerp(h[j+1])*(v-j))
}
function panel(a){
 return [[-1,-1],[1,-1],[1,1],[-1,1]].map(([i,j])=>xy([a.center[0]+i*a.sizeM[0]/2,a.center[1]+j*a.sizeM[1]/2]).join(',')).join(' ')
}
const mesh=computed(()=>{
 const {originXY:[x,y],stepM:d,heightsM:h}=t.value,faces=[]
 for(let j=h.length-2;j>=0;j--)for(let i=0;i<h[0].length-1;i++){
  const points=[[i,j],[i+1,j],[i+1,j+1],[i,j+1]].map(([a,b])=>project(x+a*d,y+b*d,h[b][a]))
  faces.push({points:points.join(' '),color:'hsl(40 62% '+Math.max(52,Math.min(88,74+4*(h[j][i]-h[j+1][i])))+'%)',coords:points})
 }
 return faces
})
const bounds=computed(()=>{
 const pts=mesh.value.flatMap(f=>f.coords).concat(props.context.site.arrays.map(a=>xy(a.center)))
 const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1])
 return [Math.min(...xs)-45,Math.min(...ys)-40,Math.max(...xs)-Math.min(...xs)+90,Math.max(...ys)-Math.min(...ys)+80].join(' ')
})
</script>
<style scoped>
.terrain-panel{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(350px,100%),1fr));gap:24px}
svg{display:block;width:100%;max-height:300px}
</style>
