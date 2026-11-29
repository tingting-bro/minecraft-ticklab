<script setup>
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import Icon from './Icon.vue'
import { COMMON_ENTITY_TYPES, EQUIPMENT_SLOTS, countRemovedEntityEntries, createEntityDraft, parseJsonObject, validateEntity } from '../sceneData.js'

const props = defineProps({ entity: { type: Object, default: () => ({}) }, entities: { type: Array, default: () => [] }, scoreboards: { type: Array, default: () => [] } })
const emit = defineEmits(['save', 'close'])
const draft = reactive(createEntityDraft(props.entity))
const nameInput = ref(null), error = ref('')
const tagsText = ref(draft.tags.join('\n')), nbtText = ref(JSON.stringify(draft.nbt, null, 2))
const typeListId = `entity-types-${draft.id}`
const equipment = reactive(Object.fromEntries(EQUIPMENT_SLOTS.map(slot => {
  const item = draft.equipment[slot.key] ?? {}
  return [slot.key, { id: item.id ?? '', count: item.count ?? 1, damage: item.damage ?? 0, data: JSON.stringify(item.data ?? {}, null, 2) }]
})))
const isPlayer = computed(() => draft.kind === 'player')
const removedRecords = computed(() => Number.isInteger(Number(draft.count)) && Number(draft.count) >= 1 ? countRemovedEntityEntries(props.scoreboards, draft.id, Number(draft.count)) : 0)
function clearSlot(slot) { Object.assign(equipment[slot], { id: '', count: 1, damage: 0, data: '{}' }) }
function commit() {
  error.value = ''
  try {
    const value = { ...draft, tags: tagsText.value.split(/\r?\n/).map(tag => tag.trim()).filter(Boolean), nbt: parseJsonObject(nbtText.value, 'NBT'), equipment: {} }
    for (const slot of EQUIPMENT_SLOTS) {
      const item = equipment[slot.key]
      if (item.id.trim()) value.equipment[slot.key] = { id: item.id, count: item.count, damage: item.damage, data: parseJsonObject(item.data, `${slot.label}物品数据`) }
      else {
        const data = parseJsonObject(item.data, `${slot.label}物品数据`)
        if (Object.keys(data).length || Number(item.count) !== 1 || Number(item.damage) !== 0) throw new Error(`${slot.label}装备需要填写物品 ID，或清空装备`)
      }
    }
    return validateEntity(value, props.entities)
  } catch (failure) { error.value = failure.message; return null }
}
function submit() { const value = commit(); if (value) emit('save', value) }
defineExpose({ commit })
onMounted(() => nextTick(() => nameInput.value?.focus()))
</script>

<template>
  <div class="modal-overlay" @mousedown.self="emit('close')">
    <section class="modal entity-edit-dialog compact-dialog" role="dialog" aria-modal="true" :aria-label="isPlayer ? '编辑玩家' : '编辑实体'">
      <header class="modal-header"><h2>{{ isPlayer ? '编辑玩家' : '编辑实体' }}</h2><button type="button" class="icon-btn close-modal" aria-label="关闭实体编辑" @click="emit('close')"><Icon name="close" /></button></header>
      <form novalidate @submit.prevent="submit">
        <div class="dialog-body entity-edit-body">
          <p v-if="error" class="entity-error" role="alert">{{ error }}</p>
          <div class="entity-fields"><label class="field"><span>名称</span><input ref="nameInput" v-model="draft.name" maxlength="100" /></label><label class="field"><span>{{ isPlayer ? '玩家类型' : '实体类型' }}</span><input v-if="isPlayer" value="minecraft:player" disabled /><input v-else v-model="draft.entity_type" :list="typeListId" maxlength="100" required /><datalist :id="typeListId"><option v-for="type in COMMON_ENTITY_TYPES" :key="type" :value="type" /></datalist></label><label class="field"><span>数量</span><input v-model.number="draft.count" type="number" min="1" max="12000" step="1" required /></label></div>
          <p v-if="removedRecords" class="entity-consequence" role="status">数量减少将移除 {{ removedRecords }} 条计分记录。取消编辑可保留原数据。</p>
          <div class="entity-fields"><label v-for="axis in ['x', 'y', 'z']" :key="axis" class="field"><span>{{ axis.toUpperCase() }}</span><input v-model.number="draft[axis]" type="number" min="-30000000" max="30000000" step="any" required /></label></div>
          <div class="entity-angles"><label class="field"><span>身体水平角</span><input v-model.number="draft.yaw" type="number" min="-360" max="360" step="any" required /></label><label class="field"><span>身体俯仰角</span><input v-model.number="draft.pitch" type="number" min="-90" max="90" step="any" required /></label><label class="field"><span>头部水平角</span><input v-model.number="draft.head_yaw" type="number" min="-360" max="360" step="any" required /></label><label class="field"><span>头部俯仰角</span><input v-model.number="draft.head_pitch" type="number" min="-90" max="90" step="any" required /></label></div>
          <details class="entity-section"><summary>装备</summary><div class="equipment-slots"><details v-for="slot in EQUIPMENT_SLOTS" :key="slot.key" class="equipment-slot"><summary><span>{{ slot.label }}</span><code v-if="equipment[slot.key].id">{{ equipment[slot.key].id }}</code></summary><div class="equipment-fields"><label class="field"><span>物品 ID</span><input v-model="equipment[slot.key].id" maxlength="100" /></label><div class="entity-fields equipment-numbers"><label class="field"><span>数量</span><input v-model.number="equipment[slot.key].count" type="number" min="1" max="255" step="1" /></label><label class="field"><span>损伤值</span><input v-model.number="equipment[slot.key].damage" type="number" min="0" max="32767" step="1" /></label><button type="button" class="btn secondary" @click="clearSlot(slot.key)">清空装备</button></div><label class="field"><span>物品数据 JSON</span><textarea v-model="equipment[slot.key].data" class="json-input" rows="4" spellcheck="false"></textarea></label></div></details></div></details>
          <details class="entity-section"><summary>标签</summary><label class="field entity-detail-content"><span>标签（每行一个）</span><textarea v-model="tagsText" rows="4" spellcheck="false"></textarea></label></details>
          <details class="entity-section"><summary>NBT</summary><div class="entity-detail-content"><p class="nbt-scope">仅保存扩展字段；未实现完整核心 NBT 解释。</p><label class="field"><span>NBT JSON</span><textarea v-model="nbtText" class="json-input" rows="7" spellcheck="false"></textarea></label></div></details>
        </div>
        <footer class="modal-footer"><button type="button" class="btn secondary" @click="emit('close')">取消编辑</button><button class="btn primary">{{ isPlayer ? '保存玩家' : '保存实体' }}</button></footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.entity-edit-dialog{width:min(720px,calc(100vw - 32px));max-height:calc(100vh - 36px);overflow:hidden}.entity-edit-dialog>form{display:flex;flex-direction:column;min-height:0;max-height:calc(100vh - 103px)}.entity-edit-body{overflow:auto;padding:22px 25px}.entity-fields{display:grid;grid-template-columns:1fr 1.35fr .7fr;gap:13px;margin-bottom:16px}.entity-angles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:18px}.field{min-width:0}.entity-section{border-top:1px solid #e4e9e6}.entity-section>summary{padding:13px 0;cursor:pointer;font-size:12px;color:#4b6256}.entity-detail-content{display:block;padding:0 0 15px}.entity-detail-content.field{display:flex}.equipment-slots{padding:0 0 15px}.equipment-slot{border:1px solid #e2e8e3;border-radius:5px;margin-bottom:6px;background:#fbfcfb}.equipment-slot>summary{padding:9px 11px;font-size:11px;cursor:pointer;color:#53685c}.equipment-slot>summary code{margin-left:14px;font-size:10px;color:#819086;overflow-wrap:anywhere}.equipment-fields{padding:5px 12px 12px;display:grid;gap:11px}.equipment-numbers{grid-template-columns:1fr 1fr auto;align-items:end;margin:0}.equipment-numbers>button{height:34px}.json-input{font-family:Consolas,"Cascadia Code",monospace;font-size:11px;line-height:1.6;tab-size:2}.entity-error,.entity-consequence{margin:0 0 15px;border-radius:5px;padding:10px 12px;font-size:11px;line-height:1.7}.entity-error{background:#fff1ef;color:#a3463c;border:1px solid #eed5d1}.entity-consequence{background:#fff8e9;color:#946f31;border:1px solid #eddfc0}.nbt-scope{font-size:11px;line-height:1.7;color:#8d7956;margin:0 0 10px}.entity-edit-dialog textarea{resize:vertical;min-height:72px;width:100%}@media(max-width:620px){.entity-angles{grid-template-columns:repeat(2,minmax(0,1fr))}.entity-fields{grid-template-columns:repeat(3,minmax(0,1fr))}.entity-edit-body{padding:16px}}
</style>
