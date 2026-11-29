<script setup>
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import Icon from './Icon.vue'
import { clone, defaults, request } from '../lib'
const props = defineProps({ project: Object, busy: Boolean })
const emit = defineEmits(['close', 'submit'])
const form = reactive({ name: props.project?.name || '', environment: { ...defaults(), ...clone(props.project?.environment || {}) } })
const resourceText = ref(JSON.stringify(props.project?.resources ?? {}, null, 2))
const nameInput = ref(null), reading = ref(false), notice = ref('')
const valid = computed(() => !!form.name.trim() && form.name.trim().length <= 100)
async function detect() {
  reading.value = true; notice.value = ''
  try {
    const value = await request('/environment')
    for (const key of ['cpu_name', 'cpu_ghz', 'cpu_cores', 'memory_gb']) form.environment[key] = value.suggested[key]
  } catch (error) { notice.value = error.message }
  finally { reading.value = false }
}
function submit() {
  if (!valid.value) return
  try {
    const resources = JSON.parse(resourceText.value || '{}')
    if (!resources || Array.isArray(resources) || typeof resources !== 'object') throw new Error('资源需要 JSON 对象')
    emit('submit', { name: form.name.trim(), environment: clone(form.environment), resources })
  } catch (error) { notice.value = `函数与资源配置无效：${error.message}` }
}
onMounted(() => nextTick(() => nameInput.value?.focus()))
</script>
<template>
  <div class="modal-overlay" @mousedown.self="!busy && emit('close')">
    <section class="modal project-dialog compact-dialog" role="dialog" aria-modal="true" :aria-label="project ? '编辑工程环境' : '创建工程'">
      <header class="modal-header"><h2>{{ project ? '编辑工程环境' : '创建工程' }}</h2><button class="icon-btn close-modal" aria-label="关闭工程配置" :disabled="busy" @click="emit('close')"><Icon name="close" /></button></header>
      <form @submit.prevent="submit">
        <div class="dialog-body">
          <label class="field"><span>工程名称</span><input ref="nameInput" v-model="form.name" required maxlength="100" /></label>
          <label class="field"><span>基岩版版本</span><input v-model="form.environment.version" maxlength="64" required /></label>
          <label class="field"><span>CPU 型号</span><input v-model="form.environment.cpu_name" maxlength="200" /></label>
          <div class="field-row"><label class="field"><span>CPU 频率 / GHz</span><input v-model.number="form.environment.cpu_ghz" type="number" min="0.1" max="20" step="0.1" required /></label><label class="field"><span>内存 / GB</span><input v-model.number="form.environment.memory_gb" type="number" min="0.25" max="4096" step="0.25" required /></label></div>
          <details class="parameter-details"><summary>CPU 参数</summary><div class="details-fields"><div class="field-row"><label class="field"><span>物理核心数</span><input v-model.number="form.environment.cpu_cores" type="number" min="1" max="256" required /></label><label class="field"><span>CPU L3 缓存 / MB</span><input v-model.number="form.environment.cache_mb" type="number" min="0" max="2048" step="0.1" aria-describedby="l3-cache-help" required /></label></div><small id="l3-cache-help">请按处理器规格填写 L3（三级）缓存容量，需手动确认。该参数参与指令耗时估算：当前模型以 16 MB 为参考，低于参考值时增加耗时，达到后不再额外加速；影响幅度待实测校准。</small><button type="button" class="btn secondary detect-hardware" :disabled="reading" @click="detect"><Icon name="chip" :size="14" />{{ reading ? '正在读取' : '读取本机配置' }}</button></div></details>
          <details class="parameter-details"><summary>世界参数</summary><div class="details-fields"><div class="field-row"><label class="field"><span>模拟距离 / 区块</span><input v-model.number="form.environment.simulation_distance" type="number" min="1" max="32" required /></label><label class="field"><span>已加载区块</span><input v-model.number="form.environment.loaded_chunks" type="number" min="1" max="65536" required /></label></div><div class="field-row"><label class="field"><span>空载 MSPT / ms</span><input v-model.number="form.environment.baseline_mspt" type="number" min="0" max="5000" step="0.1" required /></label><label class="field"><span>Y 坐标</span><input v-model.number="form.environment.world_y" type="number" min="-30000000" max="30000000" required /></label></div><div class="field-row"><label class="field"><span>随机种子</span><input v-model.number="form.environment.seed" type="number" min="0" max="2147483647" required /></label><label class="field"><span>校准系数</span><input v-model.number="form.environment.calibration_factor" type="number" min="0.001" max="10000" step="0.001" required /></label></div></div></details>
          <details class="parameter-details"><summary>函数与资源</summary><div class="details-fields"><label class="field"><span>工程资源 JSON</span><textarea v-model="resourceText" rows="8" spellcheck="false" aria-label="工程资源 JSON"></textarea></label><small>示例：{"functions":{"demo":["say Hello"]}}，保存后可执行 function demo。</small></div></details>
          <div v-if="notice" class="inline-notice warning"><Icon name="info" :size="15" />{{ notice }}</div>
        </div>
        <footer class="modal-footer"><button type="button" class="btn secondary" :disabled="busy" @click="emit('close')">取消{{ project ? '编辑' : '创建' }}</button><button class="btn primary" :disabled="!valid || busy">{{ busy ? '正在保存' : project ? '保存环境' : '创建工程' }}</button></footer>
      </form>
    </section>
  </div>
</template>
