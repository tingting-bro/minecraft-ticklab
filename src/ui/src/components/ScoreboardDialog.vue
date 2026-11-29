<script setup>
import { computed, reactive, ref, watch } from 'vue'
import Icon from './Icon.vue'
import { clone } from '../lib.js'
import { SCENE_LIMITS, entityInstanceLabel, recordIdentity, validateScoreEntry, validateScoreboards } from '../sceneData.js'

const props = defineProps({ scoreboards: { type: Array, default: () => [] }, entities: { type: Array, default: () => [] } })
const emit = defineEmits(['save', 'close'])
const draft = ref(clone(props.scoreboards))
const selectedIndex = ref(draft.value.length ? 0 : -1), error = ref(''), search = ref(''), typeFilter = ref('all'), page = ref(1)
const checkedObjectives = ref(new Set()), checkedRecords = ref(new Set()), pendingDelete = ref(null)
const recordEditor = ref(false), editingRecord = ref(-1)
const recordDraft = reactive({ holder_type: 'entity', actor_id: '', instance: 0, holder: '', value: 0 })
const objective = computed(() => draft.value[selectedIndex.value] ?? null)
const entityMap = computed(() => new Map(props.entities.map(entity => [entity.id, entity])))
const recordActor = computed(() => entityMap.value.get(recordDraft.actor_id))
const instances = computed(() => Array.from({ length: Number(recordActor.value?.count ?? 0) }, (_, index) => index))
const totals = computed(() => draft.value.reduce((result, board) => {
  for (const record of board.entries) result[record.holder_type === 'entity' ? 'entity' : 'fake']++
  return result
}, { entity: 0, fake: 0 }))
function holderLabel(record) { return record.holder_type === 'entity' ? entityInstanceLabel(entityMap.value.get(record.actor_id), record.instance) : record.holder }
function holderTypeLabel(record) { return record.holder_type === 'fake_player' ? '虚拟玩家' : entityMap.value.get(record.actor_id)?.kind === 'player' ? '玩家' : '实体' }
const filteredRecords = computed(() => {
  const query = search.value.trim().toLocaleLowerCase()
  return (objective.value?.entries ?? []).map((record, index) => ({ record, index })).filter(({ record }) => (typeFilter.value === 'all' || record.holder_type === typeFilter.value) && (!query || holderLabel(record).toLocaleLowerCase().includes(query)))
})
const pageCount = computed(() => Math.max(1, Math.ceil(filteredRecords.value.length / 100)))
const shownRecords = computed(() => filteredRecords.value.slice((page.value - 1) * 100, page.value * 100))
const allPageChecked = computed(() => shownRecords.value.length > 0 && shownRecords.value.every(({ index }) => checkedRecords.value.has(index)))
const anyPageChecked = computed(() => shownRecords.value.some(({ index }) => checkedRecords.value.has(index)))
watch([search, typeFilter, selectedIndex], () => { page.value = 1; checkedRecords.value = new Set() })
watch(pageCount, value => { page.value = Math.min(page.value, value) })
watch(() => recordDraft.actor_id, () => { if (recordDraft.instance >= Number(recordActor.value?.count ?? 0)) recordDraft.instance = 0 })
function toggle(set, index) { const result = new Set(set); result.has(index) ? result.delete(index) : result.add(index); return result }
function togglePage() {
  const result = new Set(checkedRecords.value)
  for (const { index } of shownRecords.value) allPageChecked.value ? result.delete(index) : result.add(index)
  checkedRecords.value = result
}
function resetRecordEditor() { recordEditor.value = false; editingRecord.value = -1 }
function applyRecordEdit() {
  if (!recordEditor.value) return true
  error.value = ''
  try {
    if (!objective.value) throw new Error('请先添加计分项')
    const value = validateScoreEntry(recordDraft, props.entities)
    if (objective.value.entries.some((record, index) => index !== editingRecord.value && recordIdentity(record) === recordIdentity(value))) throw new Error('当前计分项已存在这个持有者的记录，请编辑已有记录')
    if (editingRecord.value < 0 && totals.value.entity + totals.value.fake >= SCENE_LIMITS.records) throw new Error(`计分记录总数不能超过 ${SCENE_LIMITS.records}`)
    if (editingRecord.value < 0) objective.value.entries.push(value)
    else objective.value.entries[editingRecord.value] = value
    resetRecordEditor()
    return true
  } catch (failure) { error.value = failure.message; return false }
}
function selectObjective(index) { if (!applyRecordEdit()) return; selectedIndex.value = index; pendingDelete.value = null; error.value = '' }
function addObjective() {
  if (!applyRecordEdit()) return
  if (draft.value.length >= SCENE_LIMITS.objectives) { error.value = `计分项最多 ${SCENE_LIMITS.objectives} 个`; return }
  let suffix = 1, name = 'scoreboard'
  while (draft.value.some(board => board.name === name)) name = `scoreboard_${++suffix}`
  draft.value.push({ name, display_name: '', entries: [] }); selectedIndex.value = draft.value.length - 1; pendingDelete.value = null; error.value = ''
}
function changeRecordType() {
  recordDraft.actor_id = recordDraft.holder_type === 'entity' ? props.entities[0]?.id ?? '' : ''
  recordDraft.instance = 0; recordDraft.holder = ''
}
function editRecord(index = -1) {
  if (!applyRecordEdit()) return
  const value = index >= 0 ? objective.value.entries[index] : { holder_type: props.entities.length ? 'entity' : 'fake_player', actor_id: props.entities[0]?.id ?? '', instance: 0, holder: '', value: 0 }
  Object.assign(recordDraft, value); editingRecord.value = index; recordEditor.value = true; pendingDelete.value = null; error.value = ''
}
function deleteObjectives(indices) {
  if (!indices.length) return
  if (!applyRecordEdit()) return
  const records = indices.reduce((total, index) => total + (draft.value[index]?.entries.length ?? 0), 0)
  pendingDelete.value = { kind: 'objectives', indices, records }
  if (!records) confirmDelete()
}
function deleteRecords() {
  if (!checkedRecords.value.size) return
  if (!applyRecordEdit()) return
  pendingDelete.value = { kind: 'records', indices: [...checkedRecords.value], records: checkedRecords.value.size, objectiveIndex: selectedIndex.value }
}
function confirmDelete() {
  const deletion = pendingDelete.value
  if (!deletion) return
  if (deletion.kind === 'objectives') {
    const current = objective.value, indices = new Set(deletion.indices)
    draft.value = draft.value.filter((_, index) => !indices.has(index))
    selectedIndex.value = current && draft.value.includes(current) ? draft.value.indexOf(current) : Math.min(selectedIndex.value, draft.value.length - 1)
    checkedObjectives.value = new Set(); checkedRecords.value = new Set(); resetRecordEditor()
  } else {
    const board = draft.value[deletion.objectiveIndex]
    const indices = new Set(deletion.indices)
    board.entries = board.entries.filter((_, index) => !indices.has(index))
    checkedRecords.value = new Set(); resetRecordEditor()
  }
  pendingDelete.value = null; error.value = ''
}
function commit() {
  if (pendingDelete.value) { error.value = '请先确认删除或取消删除'; return null }
  if (!applyRecordEdit()) return null
  error.value = ''
  try { return validateScoreboards(draft.value, props.entities) } catch (failure) { error.value = failure.message; return null }
}
function submit() { const value = commit(); if (value) emit('save', value) }
defineExpose({ commit })
</script>

<template>
  <div class="modal-overlay" @mousedown.self="emit('close')">
    <section class="modal scoreboard-dialog compact-dialog" role="dialog" aria-modal="true" aria-label="管理计分板">
      <header class="modal-header"><h2>管理计分板</h2><button type="button" class="icon-btn close-modal" aria-label="关闭计分板" @click="emit('close')"><Icon name="close" /></button></header>
      <form novalidate @submit.prevent="submit">
        <div class="scoreboard-notices"><p v-if="error" class="scoreboard-error" role="alert">{{ error }}</p><div v-if="pendingDelete" class="scoreboard-consequence" role="alert"><p v-if="pendingDelete.kind === 'objectives'">将删除 {{ pendingDelete.indices.length }} 个计分项及 {{ pendingDelete.records }} 条记录。保存计分板后无法恢复；取消编辑可保留原数据。</p><p v-else>将删除 {{ pendingDelete.records }} 条计分记录。保存计分板后无法恢复；取消编辑可保留原数据。</p><div><button type="button" class="btn secondary" @click="pendingDelete = null">取消删除</button><button type="button" class="btn danger-solid" @click="confirmDelete">{{ pendingDelete.kind === 'objectives' ? '删除计分项' : '删除记录' }}</button></div></div></div>
        <div class="scoreboard-body">
          <aside class="objectives-pane"><div class="objective-tools"><button type="button" class="btn secondary" @click="addObjective"><Icon name="plus" :size="13" />添加计分项</button><button type="button" class="icon-btn" :disabled="!checkedObjectives.size" aria-label="删除选中计分项" @click="deleteObjectives([...checkedObjectives])"><Icon name="trash" :size="15" /></button></div><div class="objective-list"><div v-for="(board, index) in draft" :key="index" class="objective-row" :class="{ active: index === selectedIndex }"><input type="checkbox" :checked="checkedObjectives.has(index)" :aria-label="`选择计分项 ${board.name}`" @change="checkedObjectives = toggle(checkedObjectives, index)" /><button type="button" class="objective-name" @click="selectObjective(index)"><b>{{ board.name || '未命名计分项' }}</b><span>{{ board.entries.length }} 条记录</span></button><button type="button" class="icon-btn objective-delete" :aria-label="`删除计分项 ${board.name}`" @click="deleteObjectives([index])"><Icon name="trash" :size="13" /></button></div><div v-if="!draft.length" class="scoreboard-empty">暂无计分项</div></div><div class="objective-total">{{ draft.length }} 个计分项</div></aside>
          <main class="records-pane">
            <template v-if="objective"><div class="objective-fields"><label class="field"><span>计分项名称</span><input v-model="objective.name" maxlength="64" required /></label><label class="field"><span>显示名称</span><input v-model="objective.display_name" maxlength="100" /></label></div>
              <div class="record-tools"><input v-model="search" class="record-search" aria-label="搜索记录持有者" /><select v-model="typeFilter" aria-label="筛选记录类型"><option value="all">全部类型</option><option value="entity">实体与玩家</option><option value="fake_player">虚拟玩家</option></select><button type="button" class="btn secondary" @click="editRecord()">添加记录</button><button type="button" class="btn secondary" :disabled="!checkedRecords.size" @click="deleteRecords">删除记录<span v-if="checkedRecords.size"> {{ checkedRecords.size }}</span></button></div>
              <div v-if="recordEditor" class="record-editor"><div class="record-editor-fields"><label class="field"><span>持有者类型</span><select v-model="recordDraft.holder_type" @change="changeRecordType"><option value="entity" :disabled="!entities.length">实体与玩家</option><option value="fake_player">虚拟玩家</option></select></label><template v-if="recordDraft.holder_type === 'entity'"><label class="field record-actor"><span>实体组</span><select v-model="recordDraft.actor_id"><option value="" disabled>选择实体组</option><option v-for="actor in entities" :key="actor.id" :value="actor.id">{{ actor.name || actor.entity_type }} · {{ actor.count }} 个</option></select></label><label class="field"><span>实例序号</span><select v-model.number="recordDraft.instance"><option v-for="instance in instances" :key="instance" :value="instance">{{ instance + 1 }}</option></select></label></template><label v-else class="field record-actor"><span>虚拟玩家名称</span><input v-model="recordDraft.holder" maxlength="100" required /></label><label class="field"><span>分数</span><input v-model.number="recordDraft.value" type="number" min="-2147483648" max="2147483647" step="1" required /></label></div><div class="record-editor-actions"><button type="button" class="btn secondary" @click="resetRecordEditor">取消记录</button><button type="button" class="btn primary" @click="applyRecordEdit">保存记录</button></div></div>
              <div class="records-table-wrapper"><table class="records-table"><thead><tr><th class="record-check"><input type="checkbox" :checked="allPageChecked" :indeterminate="anyPageChecked && !allPageChecked" :disabled="!shownRecords.length" aria-label="选择本页记录" @change="togglePage" /></th><th>类型</th><th>持有者</th><th>分数</th><th></th></tr></thead><tbody><tr v-for="{ record, index } in shownRecords" :key="index"><td><input type="checkbox" :checked="checkedRecords.has(index)" :aria-label="`选择记录 ${holderLabel(record)}`" @change="checkedRecords = toggle(checkedRecords, index)" /></td><td>{{ holderTypeLabel(record) }}</td><td class="record-holder">{{ holderLabel(record) }}</td><td class="record-value">{{ record.value }}</td><td><button type="button" class="record-edit" @click="editRecord(index)">编辑记录</button></td></tr><tr v-if="!shownRecords.length"><td colspan="5" class="scoreboard-empty">{{ objective.entries.length ? '没有匹配的记录' : '暂无记录' }}</td></tr></tbody></table></div><div class="record-pagination"><span>{{ filteredRecords.length }} 条记录</span><div><button type="button" class="icon-btn" :disabled="page <= 1" aria-label="上一页记录" @click="page--"><Icon name="back" :size="13" /></button><span>{{ page }} / {{ pageCount }}</span><button type="button" class="icon-btn" :disabled="page >= pageCount" aria-label="下一页记录" @click="page++"><Icon name="arrow" :size="13" /></button></div></div>
            </template><div v-else class="scoreboard-empty records-empty">选择或添加计分项</div>
          </main>
        </div>
        <footer class="modal-footer scoreboard-footer"><span class="scoreboard-counts">实体与玩家记录 {{ totals.entity }} · 虚拟玩家记录 {{ totals.fake }}</span><button type="button" class="btn secondary" @click="emit('close')">取消编辑</button><button class="btn primary">保存计分板</button></footer>
      </form>
    </section>
  </div>
</template>

<style scoped>
.scoreboard-dialog{width:min(1120px,calc(100vw - 32px));max-height:calc(100vh - 36px);overflow:hidden}.scoreboard-dialog>form{display:flex;flex-direction:column;min-height:0;max-height:calc(100vh - 103px)}.scoreboard-body{display:grid;grid-template-columns:215px minmax(0,1fr);min-height:360px;overflow:hidden}.objectives-pane{display:flex;flex-direction:column;border-right:1px solid #e4e9e6;background:#fbfcfb;min-height:0}.objective-tools{display:flex;justify-content:space-between;gap:5px;padding:14px 12px;border-bottom:1px solid #e5eae6}.objective-tools>.btn{font-size:11px;padding:7px 9px}.objective-list{overflow:auto;flex:1;max-height:470px;padding:6px}.objective-row{display:flex;align-items:center;gap:7px;padding:5px 6px;border-radius:5px}.objective-row.active{background:#e9f3ee}.objective-row>input,.records-table input{accent-color:#47977b;width:13px;height:13px;flex-shrink:0}.objective-name{min-width:0;flex:1;display:flex;flex-direction:column;gap:4px;text-align:left;border:0;background:none;padding:5px 0;cursor:pointer;color:#526759}.objective-name>b{font-size:11px;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500}.objective-name>span{font-size:9px;color:#92a096}.objective-delete{width:24px;height:26px;opacity:0}.objective-row:hover .objective-delete,.objective-row:focus-within .objective-delete{opacity:1}.objective-total{font-size:10px;color:#8d9b91;padding:13px;border-top:1px solid #e5eae6}.records-pane{padding:19px 21px 12px;overflow:auto;min-width:0}.objective-fields{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:18px}.record-tools{display:flex;gap:7px;align-items:center;margin-bottom:12px}.record-tools>.record-search{flex:1;min-width:60px;width:100px}.record-tools>select{width:122px}.record-tools>.btn{white-space:nowrap;font-size:10px;padding:7px 9px}.records-table-wrapper{overflow:auto;min-height:180px;max-height:330px;border:1px solid #e4e9e6;border-radius:5px}.records-table{width:100%;border-collapse:collapse;font-size:11px;white-space:nowrap}.records-table th{position:sticky;top:0;z-index:1;background:#f7f9f7;text-align:left;color:#8a988e;font-size:10px;font-weight:400}.records-table th,.records-table td{padding:9px 10px;border-bottom:1px solid #edf0ed}.records-table tr:last-child td{border-bottom:0}.record-check{width:29px}.record-holder{max-width:235px;overflow:hidden;text-overflow:ellipsis}.record-value{font-family:Consolas,monospace}.record-edit{border:0;padding:0;background:none;color:#568b72;font-size:10px;cursor:pointer}.record-pagination{display:flex;align-items:center;justify-content:space-between;color:#919c95;font-size:10px;padding:7px 0 0}.record-pagination>div{display:flex;align-items:center;gap:6px}.record-pagination .icon-btn{width:25px;height:25px}.scoreboard-empty{text-align:center;color:#9aa59d;padding:35px 15px;font-size:11px}.records-empty{padding-top:140px}.record-editor{padding:13px;background:#f6faf7;border:1px solid #dce9df;border-radius:6px;margin-bottom:13px}.record-editor-fields{display:flex;gap:10px}.record-editor-fields>.field{width:105px;min-width:0}.record-editor-fields>.record-actor{flex:1}.record-editor-fields>.field>span{font-size:10px}.record-editor-actions{display:flex;justify-content:flex-end;gap:7px;margin-top:12px}.record-editor-actions>.btn{padding:6px 10px;font-size:10px}.scoreboard-counts{margin-right:auto;color:#91a096;font-size:10px}.scoreboard-notices{flex-shrink:0}.scoreboard-error,.scoreboard-consequence{margin:12px 18px 0;padding:10px 12px;border-radius:5px;font-size:11px;line-height:1.7}.scoreboard-error{color:#a3463c;background:#fff2ef;border:1px solid #eed5d1}.scoreboard-consequence{color:#946f31;background:#fff8e9;border:1px solid #eddfc0}.scoreboard-consequence p{margin:0 0 8px}.scoreboard-consequence>div{display:flex;justify-content:flex-end;gap:8px}.scoreboard-consequence .btn{font-size:10px;padding:6px 10px}@media(max-width:800px){.scoreboard-body{grid-template-columns:170px minmax(0,1fr)}.record-tools{flex-wrap:wrap}.record-tools>.record-search{min-width:110px}.records-pane{padding:15px 12px}.scoreboard-counts{display:none}.record-editor-fields{flex-wrap:wrap}.record-editor-fields>.record-actor{min-width:140px}}@media(max-width:540px){.scoreboard-body{grid-template-columns:130px minmax(0,1fr)}.objective-tools{padding:9px 6px}.objective-tools>.btn{font-size:9px;padding:6px}.objective-fields{grid-template-columns:1fr;gap:10px}.objective-delete{display:none}.records-pane{padding:12px 9px}}
</style>
