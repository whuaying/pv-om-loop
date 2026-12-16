<template>
  <el-button v-if="order.zone && !order.settlement && ['处理中','待复核','已关闭'].includes(order.status)" v-hasPermi="['order:transition']" link type="primary" @click="open=true">{{ verify?'核验收益':'登记投入' }}</el-button>
  <el-dialog v-model="open" append-to-body width="min(500px,94vw)" :title="order.code+' · '+order.zone+(verify?' 收益核验':' 累计实际投入')">
    <el-form label-position="top">
      <el-form-item v-for="(label,k) in fields" :key="k" :label="label"><el-input-number v-model="form[k]" :precision="3" :min="0" :max="100000000"/></el-form-item>
      <template v-if="verify">
        <p>核对同一周期的实发与未洗基线，排除限电、维修及共同降雨影响。允许负增量。模拟数据请注明来源。</p>
        <el-input v-model="form.source" maxlength="160" placeholder="周期与证据编号 / 数据来源"/>
        <el-checkbox v-model="form.comparable">已核对同周期可比性</el-checkbox>
      </template>
    </el-form>
    <template #footer><el-button @click="open=false">取消</el-button><el-button type="primary" :loading="busy" @click="save">{{ verify?'确认核验并锁定':'保存累计投入' }}</el-button></template>
  </el-dialog>
</template>
<script setup>
import { post } from '@/utils/request'
import { ElMessage } from 'element-plus'
import useStationStore from '@/store/modules/station'
const station=useStationStore()
const props=defineProps({order:Object})
const open=ref(false),busy=ref(false),form=ref({})
const verify=computed(()=>props.order.status==='已关闭'&&!!props.order.actual)
const fields=computed(()=>verify.value?{observed:'实际发电 kWh',baseline:'未洗基线 kWh',price:'结算价 元/kWh'}:{personHours:'人时',water:'用水 m³',km:'车辆里程 km',cost:'分摊后总支出 元（含返工）'})
watch(open,v=>{if(v)form.value=verify.value?{}:{...props.order.actual}})
watch(()=>[props.order.id,verify.value].join(),()=>{open.value=false})
async function save(){
  busy.value=true
  try{
    await post('/api/v1/cleaning/record',{...form.value,id:props.order.id,mode:verify.value?'verify':'actual'})
    open.value=false
    await station.refresh(true)
    ElMessage.success('已登记')
  }catch(e){ElMessage.error(e.message)}finally{busy.value=false}
}
</script>
