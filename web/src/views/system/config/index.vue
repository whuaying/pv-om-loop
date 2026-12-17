<template>
  <div class="app-container pv-page">
    <pv-page-header
      title="参数设置"
      description="模拟与判据参数，保存后立即生效；只影响本机演示，不会下发到任何设备。"
    />

    <div v-loading="loading" class="pv-grid">
      <pv-panel-card v-for="group in groups" :key="group.name" class="pv-col-6" :title="group.name">
        <el-form label-position="top" class="pv-params">
          <el-form-item v-for="it in group.list" :key="it.key" :label="it.name">
            <el-input-number
              v-if="it.type === 'number'"
              v-model="it.value"
              :min="it.min"
              :max="it.max"
              :step="it.step ?? 1"
              :precision="precisionOf(it)"
              controls-position="right"
              style="width: 100%"
            />
            <el-select v-else-if="it.type === 'select'" v-model="it.value" style="width: 100%">
              <el-option
                v-for="o in it.options || []"
                :key="o"
                :label="it.optionNames?.[o] || o"
                :value="o"
              />
            </el-select>
            <template v-else-if="it.type === 'string'">
              <el-input
                v-model="it.value"
                type="textarea"
                :autosize="{ minRows: 1, maxRows: 3 }"
                resize="none"
                clearable
              />
            </template>
            <el-switch v-else-if="it.type === 'boolean'" v-model="it.value" />
            <span v-else>{{ it.value }}</span>
            <div v-if="it.remark" class="pv-note param-remark">{{ it.remark }}</div>
          </el-form-item>
        </el-form>
      </pv-panel-card>

      <pv-panel-card v-if="!loading && !items.length" class="pv-col-12" title="参数设置">
        <app-empty-state text="暂无参数" icon="Setting">
          <el-button type="primary" plain @click="getList">重新加载</el-button>
        </app-empty-state>
      </pv-panel-card>
    </div>

    <div class="config-actions">
      <el-button
        v-hasPermi="['system:manage']"
        type="primary"
        :loading="saving"
        :disabled="!items.length"
        @click="handleSave"
      >保存</el-button>
      <el-button :disabled="!items.length" @click="handleReset">重置为未保存的值</el-button>
    </div>
  </div>
</template>

<script setup name="Config">
import { ElMessage, ElMessageBox } from 'element-plus'
import { listConfigs, saveConfigs } from '@/api/system'
import { errorMessage } from '@/utils/request'

const loading = ref(false)
const saving = ref(false)
/** 直接持有接口返回的条目，编辑即改内存副本，未保存前不影响服务端 */
const items = ref([])

/** 按 group 分组，保持接口返回顺序 */
const groups = computed(() => {
  const map = new Map()
  items.value.forEach(it => {
    const name = it.group || '其他'
    if (!map.has(name)) map.set(name, [])
    map.get(name).push(it)
  })
  return [...map.entries()].map(([name, list]) => ({ name, list }))
})

function precisionOf(it) {
  return Number.isInteger(it.step) && it.step !== 1 ? 2 : (it.step === 1 ? 0 : 2)
}

async function getList() {
  loading.value = true
  try {
    const res = await listConfigs()
    items.value = Array.isArray(res.data) ? res.data : []
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    loading.value = false
  }
}

async function handleSave() {
  try {
    await ElMessageBox.confirm('确认保存参数？保存后立即生效。', '保存提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  saving.value = true
  try {
    await saveConfigs(items.value.map(it => ({ key: it.key, value: it.value })))
    ElMessage.success('保存成功，参数已生效')
    await getList()
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    saving.value = false
  }
}

/** 放弃未保存的修改，重新拉取服务端当前值 */
async function handleReset() {
  await getList()
  ElMessage.success('已还原为已保存的参数')
}

onMounted(getList)
</script>

<style lang="scss" scoped>
.param-remark {
  margin-top: var(--space-1);
  line-height: 1.6;
}

.config-actions {
  display: flex;
  gap: var(--space-2);
  margin-top: var(--space-4);
}
</style>
