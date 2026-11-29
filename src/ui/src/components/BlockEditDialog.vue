<script setup>
import { nextTick, onMounted, reactive, ref } from 'vue'
import CommandEditor from './CommandEditor.vue'
import BlockSprite from './BlockSprite.vue'
import Icon from './Icon.vue'
import { clone, directions, directionNames, fmt, types } from '../lib'

const props = defineProps({ block: Object, blocks: Array, catalog: Object, entities: Array, scoreboards: Array, resources: Object, worldY: Number, lastRun: Object, resultStale: Boolean, resultMode: String })
const emit = defineEmits(['close', 'save'])
const draft = reactive(clone(props.block))
const commandEditor = ref(null)
const formElement = ref(null)
function commit() {
  if (!formElement.value?.reportValidity()) return null
  if (String(draft.command).length > 10000) return null
  return clone(draft)
}
function submit() { const value = commit(); if (value) emit('save', value) }
defineExpose({ commit })
onMounted(() => nextTick(() => commandEditor.value?.focus()))
</script>

<template>
  <div class="modal-overlay" @mousedown.self="emit('close')">
    <section class="modal block-edit-dialog compact-dialog" role="dialog" aria-modal="true" aria-label="编辑命令方块">
      <header class="modal-header"><BlockSprite :type="draft.type" :facing="draft.facing" :conditional="draft.conditional" :size="32" /><h2>编辑命令方块</h2><button class="icon-btn close-modal" aria-label="关闭编辑" @click="emit('close')"><Icon name="close" /></button></header>
      <form ref="formElement" @submit.prevent="submit">
        <div class="dialog-body block-edit-body">
          <div class="block-command-column"><label class="field"><span>名称</span><input v-model="draft.label" maxlength="200" /></label><div class="field"><span>命令<small>≤10000 字符</small></span><CommandEditor ref="commandEditor" v-model="draft.command" :catalog="catalog" :blocks="blocks" :entities="entities" :scoreboards="scoreboards" :resources="resources" :multiline="false" /></div><div class="field-row coordinate-row"><label class="field"><span>{{ draft.structure_source ? '画布 X' : 'X' }}</span><input v-model.number="draft.x" type="number" min="-30000000" max="30000000" step="1" required /></label><label class="field"><span>Y</span><input :value="draft.structure_source?.position[1] ?? worldY" disabled /></label><label class="field"><span>{{ draft.structure_source ? '画布 Z' : 'Z' }}</span><input v-model.number="draft.z" type="number" min="-30000000" max="30000000" step="1" required /></label></div></div>
          <div class="block-behavior-column"><div class="field-row"><label class="field"><span>类型</span><select v-model="draft.type"><option v-for="(info, type) in types" :key="type" :value="type">{{ info.short }}</option></select></label><label class="field"><span>{{ draft.structure_source ? '画布朝向' : '朝向' }}</span><select v-model="draft.facing"><option v-for="direction in directions" :key="direction" :value="direction">{{ directionNames[direction] }}</option></select></label></div><label class="field"><span>执行条件</span><select v-model="draft.conditional"><option :value="false">无条件</option><option :value="true">有条件</option></select></label><label class="field"><span>激活方式</span><select v-model="draft.always_active"><option :value="true">保持开启</option><option :value="false">红石控制</option></select></label><label v-if="!draft.always_active" class="checkbox-row"><input v-model="draft.powered" type="checkbox" /><span>接入红石信号</span></label><details class="parameter-details schedule-details"><summary>Tick 调度参数</summary><div class="details-fields"><label class="field"><span>延迟 Tick 数</span><input v-model.number="draft.delay_ticks" type="number" min="0" max="72000" step="1" required /></label><label v-if="draft.type === 'repeat'" class="checkbox-row"><input v-model="draft.execute_first_tick" type="checkbox" /><span>首 Tick 执行</span></label></div></details></div>
        </div>
        <details v-if="draft.structure_source" class="structure-source-details parameter-details"><summary>结构连接与原始坐标</summary><div class="details-fields"><small>画布移动与旋转只调整排布。指令按原始坐标执行，连锁和条件依赖沿用结构中的三维关系。</small><div class="field-row"><label v-for="(axis, index) in ['X', 'Y', 'Z']" :key="axis" class="field"><span>原始 {{ axis }}</span><input v-model.number="draft.structure_source.position[index]" type="number" min="-30000000" max="30000000" step="1" required /></label></div><small>原始朝向：{{ { east: '东', west: '西', north: '北', south: '南', up: '上', down: '下' }[draft.structure_source.facing] }} · 后续连锁：{{ draft.structure_source.next_id ? '已连接' : '无' }} · 后方条件方块：{{ draft.structure_source.condition_id ? '已保留' : '无' }}</small></div></details>
        <section v-if="lastRun?.last_tick != null" class="last-execution" aria-label="上次执行记录">
          <div class="last-execution-heading"><span>上次输出</span><span v-if="resultStale" class="execution-stale">工程已修改</span><span class="last-execution-time">Tick {{ lastRun.last_tick }}<b>{{ fmt(resultMode === 'native' ? lastRun.last_elapsed_ms : lastRun.last_cost_ms, resultMode === 'native' ? 2 : 6) }} ms</b><small>{{ resultMode === 'native' ? '控制台往返' : '估算耗时' }}</small></span></div>
          <pre>{{ lastRun.last_output }}</pre>
          <details v-if="lastRun.last_command !== draft.command"><summary>上次执行命令</summary><pre>{{ lastRun.last_command }}</pre></details>
        </section>
        <footer class="modal-footer"><button type="button" class="btn secondary" @click="emit('close')">取消编辑</button><button class="btn primary"><Icon name="check" :size="15" />保存方块</button></footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.structure-source-details{margin:0 24px 16px}.structure-source-details small{line-height:1.8;color:#81958b}.structure-source-details .field-row{display:flex;gap:10px}.structure-source-details .field{flex:1;min-width:0}
.last-execution{margin:0 24px 16px;border-top:1px solid #e5ebe7;padding-top:16px}.last-execution-heading{display:flex;align-items:center;gap:12px;font-size:12px;color:#6c7d73}.last-execution-time{margin-left:auto;display:flex;align-items:baseline;gap:10px;font-size:11px;font-variant-numeric:tabular-nums}.last-execution-time b{font-weight:500;color:#3a5748}.last-execution-time small{font-size:10px;color:#85928a}.last-execution pre{margin:10px 0 0;padding:10px 12px;background:#f8faf8;border:1px solid #e6ece7;border-radius:4px;max-height:116px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.6 Consolas,'Microsoft YaHei',monospace;color:#4e6558}.execution-stale{font-size:11px;color:#9b7c47}.last-execution details{margin-top:10px}.last-execution summary{font-size:11px;color:#809087;cursor:pointer}
</style>
