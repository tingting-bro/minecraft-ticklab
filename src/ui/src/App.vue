<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import Icon from './components/Icon.vue'
import BlockSprite from './components/BlockSprite.vue'
import ProjectDialog from './components/ProjectDialog.vue'
import BlockCanvas from './components/BlockCanvas.vue'
import MetricsPanel from './components/MetricsPanel.vue'
import CommandEditor from './components/CommandEditor.vue'
import BlockEditDialog from './components/BlockEditDialog.vue'
import EntityEditDialog from './components/EntityEditDialog.vue'
import ScoreboardDialog from './components/ScoreboardDialog.vue'
import ShortcutSettings from './components/ShortcutSettings.vue'
import StructureImport from './components/StructureImport.vue'
import { mergeStructure } from './structureImport'
import { allSceneIds, selectionAfterClick, moveScene, removeScene, duplicateScene, cleanScoreReferences, countScoreReferences } from './sceneSelection'
import { block, clone, directions, directionNames, download, request, types, vectors } from './lib'

const props = defineProps({ bootstrap: Object })
const projects = ref(props.bootstrap?.projects ?? []), project = ref(null), loading = ref(!props.bootstrap), connected = ref(props.bootstrap?.health?.status === 'ok')
const showCreate = ref(false), showSettings = ref(false), dialogBusy = ref(false)
const selectedId = ref(null), placement = ref(null), context = ref(null), canvas = ref(null)
const result = ref(null), resultStale = ref(false), running = ref(false), ticks = ref(100), catalog = shallowRef(props.bootstrap?.catalog ?? null)
const lastRunProject = ref(null)
const saveState = ref('saved'), dirty = ref(false), initializing = ref(false), toast = ref(null)
const batch = ref(null), deleteTarget = ref(null), fileInput = ref(null)
const structureInput = ref(null), structureImport = ref(null), structureArriving = ref(false)
const editBlockId = ref(null), runConfig = ref(null), showResults = ref(false), moreOpen = ref(false)
const blockEditDialog = ref(null), projectRowMenu = ref(null)
const selection = ref([]), editEntityId = ref(null), entityEditDialog = ref(null), scoreboardDialog = ref(null)
const showScoreboards = ref(false), showShortcuts = ref(false), sceneDelete = ref(null)
const runPhase = ref(''), runElapsed = ref(0)
let runTimer
let saveTimer, toastTimer, savePromise = null
const selected = computed(() => project.value?.blocks.find(item => item.id === selectedId.value))
const selectedBlocks = computed(() => { const ids = new Set(selection.value); return project.value?.blocks.filter(item => ids.has(item.id)) || [] })
const hasProject = computed(() => !!project.value)
const editingBlock = computed(() => project.value?.blocks.find(item => item.id === editBlockId.value))
const editingEntity = computed(() => project.value?.entities.find(item => item.id === editEntityId.value))
const selectedEntity = computed(() => project.value?.entities.find(item => item.id === selectedId.value))
const selectedObject = computed(() => selected.value || selectedEntity.value)
const selectedLabel = computed(() => selection.value.length > 1 ? '所选对象' : selected.value ? '方块' : selectedEntity.value?.kind === 'player' ? '玩家' : '实体')
const selectedLastRun = computed(() => result.value?.blocks.find(item => item.block_id === editBlockId.value))
const saveText = computed(() => ({ saved: '所有更改已保存', dirty: '有未保存的更改', saving: '正在保存…', error: '保存失败，点击重试' }[saveState.value]))
function notify(message, kind = 'success') { toast.value = { message, kind }; clearTimeout(toastTimer); toastTimer = setTimeout(() => { toast.value = null }, 5000) }
function handleError(error) { console.error(error); notify(error.message || '操作失败，请检查后端连接', 'error') }
async function refresh() {
  loading.value = true
  try { const [list, health, commands] = await Promise.all([request('/project-summaries'), request('/health'), request('/commands?compact=true')]); projects.value = list; connected.value = health.status === 'ok'; catalog.value = commands }
  catch (error) { connected.value = false; handleError(error) }
  finally { loading.value = false }
}
function markDirty() {
  if (initializing.value || !project.value) return
  dirty.value = true; saveState.value = 'dirty'; clearTimeout(saveTimer)
  saveTimer = setTimeout(() => saveProject().catch(() => {}), 900)
}
const sceneSignature = value => JSON.stringify({ environment: value.environment, blocks: value.blocks, entities: value.entities, scoreboards: value.scoreboards, resources: value.resources })
const availableSceneIds = computed(() => new Set(project.value ? allSceneIds(project.value) : []))
watch(() => project.value && [project.value.environment, project.value.blocks, project.value.entities, project.value.scoreboards, project.value.resources], () => {
  markDirty()
  if (!initializing.value && result.value) resultStale.value = true
}, { deep: true, flush: 'post' })
watch(() => project.value && [project.value.name, project.value.viewport], markDirty, { deep: true, flush: 'post' })
async function saveProject() {
  await nextTick() // Flush batched edits before deciding whether a save is needed.
  clearTimeout(saveTimer)
  if (savePromise) return savePromise
  if (!project.value || !dirty.value) return project.value
  savePromise = (async () => {
    try {
      while (dirty.value && project.value) {
        const snapshot = clone(project.value)
        dirty.value = false; saveState.value = 'saving'
        try {
          const saved = await request(`/projects/${snapshot.id}`, { method: 'PUT', body: JSON.stringify(snapshot) })
          if (project.value?.id === snapshot.id) project.value.updated_at = saved.updated_at
          const index = projects.value.findIndex(item => item.id === saved.id)
          if (index >= 0) projects.value[index] = saved
          else projects.value.unshift(saved)
        } catch (error) { dirty.value = true; saveState.value = 'error'; throw error }
      }
      saveState.value = 'saved'
      return project.value
    } catch (error) { handleError(error); throw error }
    finally { savePromise = null }
  })()
  return savePromise
}
function loadProject(value) {
  initializing.value = true
  project.value = clone(value)
  dirty.value = false; saveState.value = 'saved'; setSelection([]); result.value = null; lastRunProject.value = null; resultStale.value = false; placement.value = null; editEntityId.value = null; editBlockId.value = null; showResults.value = false; showScoreboards.value = false; showShortcuts.value = false; sceneDelete.value = null; context.value = null
  nextTick(() => { initializing.value = false })
}
async function openProject(value) { try { await saveProject(); loadProject(await request(`/projects/${value.id}`)) } catch (error) { if (saveState.value !== 'error') handleError(error) } }
async function back() { try { await saveProject(); initializing.value = true; project.value = null; nextTick(() => { initializing.value = false }); result.value = null; setSelection([]); placement.value = null } catch {} }
async function submitProject(form) {
  dialogBusy.value = true
  try {
    if (showSettings.value && project.value) {
      project.value.name = form.name; project.value.environment = form.environment; project.value.resources = form.resources
      await saveProject(); showSettings.value = false; notify('工程环境已更新')
    } else {
      const created = await request('/projects', { method: 'POST', body: JSON.stringify({ ...form, blocks: [], entities: [], scoreboards: [], viewport: { x: 120, y: 110, zoom: 1 } }) })
      projects.value.unshift(created); loadProject(created); showCreate.value = false; notify('工程已创建')
    }
  } catch (error) { if (saveState.value !== 'error') handleError(error) }
  finally { dialogBusy.value = false }
}
async function deleteProject() {
  const target = deleteTarget.value
  if (!target) return
  try { await request(`/projects/${target.id}`, { method: 'DELETE' }); projects.value = projects.value.filter(item => item.id !== target.id); deleteTarget.value = null; notify('工程已删除') } catch (error) { handleError(error) }
}
function setSelection(ids) {
  selection.value = [...new Set(ids)].filter(id => availableSceneIds.value.has(id))
  selectedId.value = selection.value.at(-1) || null
}
function selectScene({ id, toggle = false, add = false, preserve = false }) {
  setSelection(selectionAfterClick(selection.value, id, { toggle, add, preserve }))
}
function selectMany({ ids, additive = false }) { setSelection(additive ? [...selection.value, ...ids] : ids) }
function place(type, cell) {
  if (!project.value) return
  if (type === 'entity' || type === 'player') {
    if (project.value.entities.length >= 2000 || project.value.entities.reduce((sum, item) => sum + item.count, 0) >= 12000) return notify('实体与玩家最多 2000 组、合计 12000 个', 'error')
    const item = { id: crypto.randomUUID(), kind: type, entity_type: type === 'player' ? 'minecraft:player' : 'minecraft:armor_stand', name: '', count: 1, x: cell.x + .5, y: project.value.environment.world_y, z: cell.z + .5, yaw: 0, pitch: 0, head_yaw: 0, head_pitch: 0, tags: [], equipment: {}, nbt: {} }
    project.value.entities.push(item); setSelection([item.id]); return
  }
  if (occupied(cell)) return notify('目标格子已有命令方块', 'error')
  const item = block(type, cell.x, cell.z)
  project.value.blocks.push(item); setSelection([item.id])
}
function occupied(cell, except) { return project.value.blocks.some(item => item.id !== except && item.x === cell.x && item.z === cell.z) }
function moveSelection({ ids, dx, dz }) {
  if (!ids.length || (!dx && !dz)) return
  try { Object.assign(project.value, moveScene(project.value, ids, dx, dz)) } catch (error) { handleError(error) }
}
function rotate() {
  if (!project.value || !selection.value.length) return
  const ids = new Set(selection.value)
  project.value.blocks = project.value.blocks.map(item => ids.has(item.id) ? { ...item, facing: directions[(directions.indexOf(item.facing) + 1) % 4] } : item)
  project.value.entities = project.value.entities.map(item => ids.has(item.id) ? { ...item, yaw: (item.yaw + 90) % 360, head_yaw: (item.head_yaw + 90) % 360 } : item)
  context.value = null
}
function remove() {
  if (!selection.value.length) return
  const ids = [...selection.value], references = countScoreReferences(project.value.scoreboards, ids)
  context.value = null
  sceneDelete.value = { ids, references }
}
function applyRemoval(ids) { Object.assign(project.value, removeScene(project.value, ids)); setSelection([]); sceneDelete.value = null }
function duplicate() {
  if (!selection.value.length) return
  const ids = [...selection.value], selected = new Set(ids)
  const sourceBlocks = project.value.blocks.filter(item => selected.has(item.id))
  const occupiedCells = new Set(project.value.blocks.map(item => `${item.x},${item.z}`))
  let offset = null
  for (let radius = 1; radius <= 50 && !offset; radius++) for (const [dx, dz] of [[radius, 0], [0, radius], [-radius, 0], [0, -radius]]) {
    if (!sourceBlocks.some(item => occupiedCells.has(`${item.x + dx},${item.z + dz}`))) { offset = { dx, dz }; break }
  }
  if (!offset) return notify('附近没有可用的复制位置', 'error')
  try {
    const { copiedIds, ...state } = duplicateScene(project.value, ids, offset.dx, offset.dz)
    Object.assign(project.value, state); setSelection(copiedIds); context.value = null
  } catch (error) { handleError(error) }
}
function openContext(event, id) {
  if (!id) { context.value = null; return }
  if (!selection.value.includes(id)) setSelection([id])
  selectedId.value = id
  context.value = { x: Math.max(0, Math.min(event.clientX, window.innerWidth - 194)), y: Math.max(0, Math.min(event.clientY, window.innerHeight - 215)), id }
}
function editContext() {
  if (selection.value.length !== 1) return
  if (selected.value) editBlockId.value = selectedId.value
  else editEntityId.value = selectedId.value
  context.value = null
}
function editEntity(id) { setSelection([id]); editEntityId.value = id; context.value = null }
function editBlock(id) { setSelection([id]); editBlockId.value = id; context.value = null }
function saveEntity(draft) {
  const index = project.value.entities.findIndex(item => item.id === draft.id)
  if (index < 0) return false
  if (!Number.isInteger(draft.count) || draft.count < 1 || draft.count > 12000 || project.value.entities.reduce((sum, item) => sum + (item.id === draft.id ? 0 : item.count), draft.count) > 12000) { notify('实体与玩家合计不能超过 12000 个', 'error'); return false }
  if (project.value.blocks.some(item => item.id === draft.id)) { notify('场景对象 ID 不能重复', 'error'); return false }
  project.value.entities[index] = clone(draft)
  project.value.scoreboards = cleanScoreReferences(project.value.scoreboards, project.value.entities)
  editEntityId.value = null
  return true
}
function saveScoreboards(value) {
  if (value.length > 512 || value.reduce((sum, board) => sum + board.entries.length, 0) > 50000) { notify('计分项不能超过 512 个，记录不能超过 50000 条', 'error'); return false }
  project.value.scoreboards = cleanScoreReferences(clone(value), project.value.entities)
  showScoreboards.value = false
  return true
}
function saveBlock(draft) {
  const position = { x: Number(draft.x), z: Number(draft.z) }
  if (![position.x, position.z].every(value => Number.isInteger(value) && Math.abs(value) <= 30000000)) { notify('坐标需要是范围内的整数', 'error'); return false }
  if (occupied(position, draft.id)) { notify('目标格子已被占用', 'error'); return false }
  const index = project.value.blocks.findIndex(item => item.id === draft.id)
  if (index < 0) return false
  project.value.blocks[index] = { ...clone(draft), ...position }
  editBlockId.value = null
  return true
}
function configureRun(trigger = null) {
  if (!project.value || running.value) return
  if (!project.value.blocks.length) return notify('请先放置命令方块', 'error')
  const selectedOnly = trigger !== null || (selection.value.length > 1 && selectedBlocks.value.length > 0)
  const candidates = trigger !== null ? project.value.blocks.filter(item => trigger.includes(item.id)) : selectedOnly ? selectedBlocks.value : project.value.blocks
  const roots = candidates.filter(item => item.type === 'impulse' || item.type === 'repeat')
  if (!roots.length) return notify(selectedOnly ? '所选方块中没有脉冲或循环入口，连锁方块需要由入口触发' : '工程中没有脉冲或循环命令方块入口', 'info')
  runConfig.value = { ticks: ticks.value, trigger_ids: roots.map(item => item.id), selectedOnly }
  context.value = null; moreOpen.value = false
}
function confirmRun() {
  if (!runConfig.value || !Number.isSafeInteger(Number(runConfig.value.ticks)) || Number(runConfig.value.ticks) < 1) return notify('Tick 数需要是正整数', 'error')
  const config = runConfig.value
  ticks.value = Number(config.ticks); runConfig.value = null
  run(ticks.value, config.trigger_ids)
}
function showBatch() {
  let x = selectedObject.value ? Math.floor(selectedObject.value.x) + 1 : 0, z = Math.floor(selectedObject.value?.z || 0)
  while (occupied({ x, z })) z++
  batch.value = { text: '', x, z, facing: 'east', root: 'impulse' }
}
function importBatch() {
  const lines = batch.value.text.split(/\r?\n/).map(line => line.trim()).filter(line => line && !line.startsWith('#')).map(line => line.replace(/^\//, ''))
  if (!lines.length) return notify('请先输入至少一条指令', 'error')
  if (lines.some(line => line.length > 10000)) return notify('每条指令不能超过 10000 个字符', 'error')
  if (![batch.value.x, batch.value.z].every(Number.isInteger)) return notify('起点坐标必须是整数', 'error')
  const [dx, dz] = vectors[batch.value.facing]
  const items = lines.map((command, index) => ({ ...block(index ? 'chain' : batch.value.root, batch.value.x + index * dx, batch.value.z + index * dz), command, facing: batch.value.facing }))
  if (items.some(item => Math.abs(item.x) > 30000000 || Math.abs(item.z) > 30000000)) return notify('坐标超出范围', 'error')
  const collision = items.find(item => occupied(item))
  if (collision) return notify(`格子 (${collision.x}, ${collision.z}) 已占用，整批尚未导入`, 'error')
  project.value.blocks = project.value.blocks.concat(items); setSelection([items[0].id]); batch.value = null; placement.value = null
  nextTick(() => canvas.value?.fit()); notify(`已放入 ${items.length} 个命令方块`)
}
const frame = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))
async function importStructureFile(event) {
  const file = event.target.files?.[0]; event.target.value = ''
  if (!file || !project.value || (structureImport.value && !structureImport.value.error)) return
  const state = { filename: file.name, stage: 0, progress: 8, done: false, error: '', summary: null }
  structureImport.value = state
  const update = values => Object.assign(structureImport.value, values)
  const projectId = project.value.id
  placement.value = null; context.value = null; moreOpen.value = false
  try {
    await frame()
    if (!file.name.toLowerCase().endsWith('.mcstructure')) throw new Error('请选择 .mcstructure 原版结构文件')
    if (file.size > 64 * 1024 * 1024) throw new Error('结构文件不能超过 64 MiB')
    const data = await file.arrayBuffer()
    update({ stage: 1, progress: 28 })
    const started = performance.now()
    const response = await request(`/structures/import?filename=${encodeURIComponent(file.name)}`, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: data, timeoutMs: 60000 })
    update({ stage: 2, progress: 65, summary: response.summary })
    await pause(Math.max(0, 800 - (performance.now() - started)))
    if (project.value?.id !== projectId) throw new Error('当前工程已切换，请重新导入')
    const items = mergeStructure(project.value, response.blocks)
    update({ stage: 3, progress: 88 })
    // Mount the scene behind the overlay before its completion transition.
    structureArriving.value = true
    canvas.value?.fit(null, items)
    project.value.blocks = project.value.blocks.concat(items)
    setSelection([items.find(item => item.type !== 'chain')?.id || items[0].id])
    await nextTick()
    await canvas.value?.whenReady()
    await frame()
    update({ done: true, progress: 100 })
    await pause(800)
    structureImport.value = null
    await pause(500)
    structureArriving.value = false
    notify(`已导入 ${items.length} 个命令方块 · ${response.summary.connections} 条连接${response.summary.vertical_connections ? ` · ${response.summary.vertical_connections} 条竖直连接已展开` : ''}`)
  } catch (error) {
    structureArriving.value = false
    update({ error: error.message || '结构导入失败' })
  }
}
async function run(count = ticks.value, trigger = []) {
  if (!project.value || running.value) return
  if (!project.value.blocks.length) return notify('先放入一个命令方块，再执行', 'error')
  if (!Number.isSafeInteger(Number(count)) || Number(count) < 1) return notify('运行时长需要是正整数 Tick', 'error')
  running.value = true; context.value = null; placement.value = null
  runPhase.value = '正在保存工程'; runElapsed.value = 0
  const started = Date.now()
  runTimer = setInterval(() => { runElapsed.value = Math.floor((Date.now() - started) / 1000) }, 500)
  try {
    await saveProject()
    const snapshot = clone(project.value)
    const signature = sceneSignature(snapshot)
    runPhase.value = '正在执行本地指令算法'
    const response = await request('/simulate', { method: 'POST', timeoutMs: 0, body: JSON.stringify({ project: snapshot, backend: 'estimated', ticks: Number(count), trigger_ids: trigger, start_tick: 0 }) })
    if (project.value?.id === snapshot.id) {
      result.value = response; lastRunProject.value = snapshot; resultStale.value = sceneSignature(project.value) !== signature
      notify(`执行完成 · ${response.summary.executions} 次执行 · ${response.summary.failed} 次失败`, response.warnings?.length || response.summary.failed ? 'info' : 'success')
    }
  } catch (error) { if (saveState.value !== 'error') handleError(error) }
  finally { clearInterval(runTimer); running.value = false }
}
function executeSelected() { if (!selected.value) return; if (selected.value.type === 'chain') return notify('连锁方块需要由前一个方块触发', 'info'); configureRun([selected.value.id]) }
async function exportProject() { if (!project.value) return; try { await download(`${project.value.name}.ticklab.json`, clone(project.value)) } catch (error) { handleError(error) } }
async function exportReport() { if (!result.value) return; try { await download(`${project.value.name}.report.json`, { exported_at: new Date().toISOString(), project: clone(lastRunProject.value), ...(resultStale.value ? { edited_project: clone(project.value) } : {}), stale: resultStale.value, result: result.value }) } catch (error) { handleError(error) } }
async function importProject(event) {
  const file = event.target.files?.[0]; event.target.value = ''
  if (!file) return
  try {
    if (file.size > 10 * 1024 * 1024) throw new Error('工程文件不能大于 10 MiB')
    const raw = JSON.parse(await file.text())
    const source = raw.project || raw
    if (!source.name || !source.environment || !Array.isArray(source.blocks) || !Array.isArray(source.entities) || !Array.isArray(source.scoreboards)) throw new Error('这不是有效的 TickLab 工程文件')
    if (project.value) await saveProject()
    const created = await request('/projects', { method: 'POST', body: JSON.stringify({ name: String(source.name).slice(0, 94) + ' · 导入', environment: source.environment, blocks: source.blocks, entities: source.entities, scoreboards: source.scoreboards, resources: source.resources ?? {}, viewport: source.viewport }) })
    projects.value.unshift(created); loadProject(created); notify('工程已导入为独立副本')
  } catch (error) { handleError(error) }
}
function dragPalette(event, type) { event.dataTransfer.effectAllowed = 'copy'; event.dataTransfer.setData('application/ticklab-block', type); placement.value = null }
function commitOpenDrafts() {
  if (editingBlock.value) {
    const draft = blockEditDialog.value?.commit()
    if (!draft) { notify('请修正方块设置后保存', 'error'); return false }
    if (!saveBlock(draft)) return false
  }
  if (editingEntity.value) {
    const draft = entityEditDialog.value?.commit()
    if (!draft) { notify('请修正实体或玩家设置后保存', 'error'); return false }
    if (!saveEntity(draft)) return false
  }
  if (showScoreboards.value) {
    const draft = scoreboardDialog.value?.commit()
    if (!draft) { notify('请修正计分板设置后保存', 'error'); return false }
    if (!saveScoreboards(draft)) return false
  }
  return true
}
function keydown(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.defaultPrevented) return
  if (structureImport.value) return
  if (event.key === 'Escape') { context.value = null; placement.value = null; moreOpen.value = false; canvas.value?.cancelDrag(); if (!dialogBusy.value) { showCreate.value = false; showSettings.value = false; batch.value = null; editBlockId.value = null; editEntityId.value = null; runConfig.value = null; showResults.value = false; showScoreboards.value = false; showShortcuts.value = false; deleteTarget.value = null; sceneDelete.value = null; setSelection([]) } return }
  const typing = ['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName) || event.target.isContentEditable
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    if (project.value) {
      event.preventDefault()
      if (!commitOpenDrafts()) return
      if (batch.value?.text.trim()) { notify('请先导入指令或取消导入', 'error'); return }
      if (showCreate.value || showSettings.value) { notify('请先保存工程配置或取消编辑', 'error'); return }
      saveProject().catch(() => {})
    }
    return
  }
  if (!project.value || typing || showCreate.value || showSettings.value || batch.value || editBlockId.value || editEntityId.value || runConfig.value || showResults.value || showScoreboards.value || showShortcuts.value || sceneDelete.value || deleteTarget.value) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a') { event.preventDefault(); setSelection(allSceneIds(project.value)) }
  else if (event.key === 'Delete' || event.key === 'Backspace') { event.preventDefault(); remove() }
  else if (event.key.toLowerCase() === 'r' && !event.ctrlKey && !event.metaKey) rotate()
  else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'd') { event.preventDefault(); duplicate() }
  else if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); configureRun() }
}
function date(value) { return new Date(value).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) }
function beforeUnload(event) { if (dirty.value || saveState.value === 'saving' || savePromise) { event.preventDefault(); event.returnValue = '' } }
function closeError(event) { notify(event.detail || '关闭前保存失败', 'error') }
const desktopBridge = { prepareClose: async () => {
  try {
    if (structureImport.value && !structureImport.value.error) { notify('结构正在导入，请稍候', 'info'); return false }
    if (batch.value?.text.trim()) { notify('请先导入指令或取消导入', 'error'); return false }
    if (!commitOpenDrafts()) return false
    if (showCreate.value || showSettings.value) { notify('请先保存工程配置或取消编辑', 'error'); return false }
    await saveProject(); return !dirty.value
  } catch { return false }
} }
onMounted(() => { if (!props.bootstrap) refresh(); window.ticklabDesktop = desktopBridge; window.addEventListener('keydown', keydown); window.addEventListener('beforeunload', beforeUnload); window.addEventListener('ticklab-close-error', closeError) })
onBeforeUnmount(() => { clearTimeout(saveTimer); clearTimeout(toastTimer); window.removeEventListener('keydown', keydown); window.removeEventListener('beforeunload', beforeUnload); window.removeEventListener('ticklab-close-error', closeError); if (window.ticklabDesktop === desktopBridge) delete window.ticklabDesktop })
</script>

<template>
  <div class="app-shell compact-shell" :class="{ 'in-workspace': hasProject }" @click="context = null; moreOpen = false; projectRowMenu = null">
    <template v-if="!project">
      <header class="compact-home-header">
        <div class="compact-brand"><Icon name="cube" :size="23" /><h1>TickLab</h1></div>
        <div class="compact-header-actions"><button class="btn secondary" @click="fileInput.click()"><Icon name="upload" :size="16" />导入工程<small class="import-limit">JSON ≤10 MiB</small></button><button class="btn primary" :disabled="!connected" @click="showCreate = true"><Icon name="plus" :size="16" />创建工程</button></div>
      </header>
      <main class="compact-projects">
        <div class="compact-projects-title"><h2>工程</h2><button class="icon-btn" :disabled="loading" title="刷新工程" aria-label="刷新工程" @click="refresh"><Icon name="reset" :size="16" /></button></div>
        <div v-if="!connected && !loading" class="backend-error"><Icon name="info" :size="19" /><span>无法连接本地引擎</span><button class="btn secondary" @click="refresh">重新连接</button></div>
        <div class="project-list">
          <div class="project-list-heading"><span>名称</span><span>版本</span><span>修改时间</span><span></span></div>
          <div v-for="item in projects" :key="item.id" class="project-list-row">
            <span class="project-row-name"><Icon name="folder" :size="18" /><b>{{ item.name }}</b></span><span class="project-row-version">基岩版 {{ item.environment.version }}</span><span class="project-row-date">{{ date(item.updated_at) }}</span>
            <div class="project-row-actions"><button class="btn secondary" @click="openProject(item)">打开工程</button><div class="more-container"><button class="icon-btn" aria-label="工程更多操作" aria-haspopup="menu" :aria-expanded="projectRowMenu === item.id" @click.stop="projectRowMenu = projectRowMenu === item.id ? null : item.id"><Icon name="more" :size="18" /></button><div v-if="projectRowMenu === item.id" class="more-menu project-row-menu" role="menu" @click.stop><button class="danger" @click="projectRowMenu = null; deleteTarget = item"><Icon name="trash" :size="15" />删除工程</button></div></div></div>
          </div>
          <div v-if="!projects.length && !loading" class="empty-project-list">暂无工程</div>
        </div>
      </main>
    </template>
    <template v-else>
      <header class="compact-workspace-header">
        <button class="btn return-project" :disabled="running" @click="back"><Icon name="back" :size="17" />返回工程</button>
        <span class="compact-header-divider"></span><h1>{{ project.name }}</h1><span v-if="dirty || saveState === 'saving'" class="unsaved-dot" :title="saveText"></span>
        <div class="compact-header-actions"><button class="btn secondary" :disabled="running || !!structureImport" @click="structureInput.click()"><Icon name="cube" :size="15" />导入结构</button><button class="btn primary" :disabled="running" @click="configureRun()"><Icon :name="running ? 'clock' : 'play'" :size="15" />{{ running ? '正在执行' : '执行' }}</button><button class="btn secondary" :disabled="!result" @click="showResults = true"><Icon name="chart" :size="16" />查看结果</button><div class="more-container"><button class="btn secondary" aria-haspopup="menu" :aria-expanded="moreOpen" @click.stop="moreOpen = !moreOpen">更多<Icon name="down" :size="14" /></button><div v-if="moreOpen" class="more-menu" role="menu" @click.stop>
          <button @click="moreOpen = false; saveProject().catch(() => {})"><Icon name="save" :size="15" />保存工程</button>
          <button @click="moreOpen = false; showSettings = true"><Icon name="settings" :size="15" />编辑环境</button>
          <button @click="moreOpen = false; showBatch()"><Icon name="terminal" :size="15" />导入指令</button>
          <button @click="moreOpen = false; exportProject()"><Icon name="download" :size="15" />导出工程<small class="import-limit">JSON ≤10 MiB</small></button>
          <button :disabled="running" @click="moreOpen = false; fileInput.click()"><Icon name="upload" :size="15" />导入工程<small class="import-limit">JSON ≤10 MiB</small></button>
          <button @click="moreOpen = false; showShortcuts = true"><Icon name="settings" :size="15" />打开设置</button>
          <button @click="moreOpen = false; canvas?.fit()"><Icon name="target" :size="15" />适应画布</button>
          <button :disabled="!result" @click="moreOpen = false; result = null; lastRunProject = null; resultStale = false"><Icon name="reset" :size="15" />清除结果</button>
        </div></div></div>
      </header>
      <div class="workbench compact-workbench">
        <aside class="compact-palette" aria-label="场景对象">
          <section class="palette-group"><h2>命令方块</h2><button v-for="(info, type) in types" :key="type" class="compact-palette-item" :class="{ active: placement === type }" :aria-pressed="placement === type" draggable="true" @dragstart="dragPalette($event, type)" @click="placement = placement === type ? null : type"><BlockSprite :type="type" :size="35" /><span>{{ info.name }}</span></button></section>
          <section class="palette-group"><h2>实体</h2><button class="compact-palette-item" :class="{ active: placement === 'entity' }" :aria-pressed="placement === 'entity'" draggable="true" @dragstart="dragPalette($event, 'entity')" @click="placement = placement === 'entity' ? null : 'entity'"><span class="palette-actor-icon entity"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="12" cy="8" r="3"/><path d="M12 11v7M6 13h12M8 21l4-4 4 4"/></svg></span><span>实体</span></button></section>
          <section class="palette-group"><h2>玩家</h2><button class="compact-palette-item" :class="{ active: placement === 'player' }" :aria-pressed="placement === 'player'" draggable="true" @dragstart="dragPalette($event, 'player')" @click="placement = placement === 'player' ? null : 'player'"><span class="palette-actor-icon player"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="12" cy="8" r="3"/><path d="M6 20v-3a6 6 0 0 1 12 0v3"/></svg></span><span>玩家</span></button></section>
          <section class="palette-group"><h2>计分板</h2><button class="compact-palette-item palette-action" @click="showScoreboards = true"><span class="palette-actor-icon scoreboard"><Icon name="layers" :size="22" /></span><span>管理计分板</span></button></section>
        </aside>
        <main class="workspace-center"><div class="canvas-area"><BlockCanvas ref="canvas" :blocks="project.blocks" :entities="project.entities" :viewport="project.viewport" :selected-ids="selection" :placement="placement" :arriving="structureArriving" :world-y="project.environment.world_y" @select="selectScene" @select-many="selectMany" @move-selection="moveSelection" @place="place" @viewport="project.viewport = $event" @context="openContext" @edit-block="editBlock" @edit-entity="editEntity" @cancel-placement="placement = null"/><div v-if="running" class="running-overlay" role="status"><div class="run-progress"><span class="spinner"></span><strong>{{ runPhase }}</strong><span>已等待 {{ runElapsed }} 秒</span></div></div></div></main>
      </div>
    </template>

    <input ref="fileInput" type="file" accept=".json,application/json" class="visually-hidden" @change="importProject" />
    <input ref="structureInput" type="file" accept=".mcstructure" aria-label="选择原版结构文件" class="visually-hidden" @change="importStructureFile" />
    <Transition name="structure-overlay"><StructureImport v-if="structureImport" :state="structureImport" @close="structureImport = null" @retry="structureInput.click()" /></Transition>
    <ProjectDialog v-if="showCreate || showSettings" :project="showSettings ? project : null" :busy="dialogBusy" @close="!dialogBusy && (showCreate = false, showSettings = false)" @submit="submitProject" />
    <BlockEditDialog v-if="editingBlock" ref="blockEditDialog" :key="editingBlock.id" :block="editingBlock" :blocks="project.blocks" :entities="project.entities" :scoreboards="project.scoreboards" :resources="project.resources" :catalog="catalog" :world-y="project.environment.world_y" :last-run="selectedLastRun" :result-mode="result?.mode" :result-stale="resultStale" @close="editBlockId = null" @save="saveBlock" />
    <EntityEditDialog v-if="editingEntity" ref="entityEditDialog" :key="editingEntity.id" :entity="editingEntity" :entities="project.entities" :scoreboards="project.scoreboards" @close="editEntityId = null" @save="saveEntity" />
    <ScoreboardDialog v-if="showScoreboards" ref="scoreboardDialog" :scoreboards="project.scoreboards" :entities="project.entities" @close="showScoreboards = false" @save="saveScoreboards" />
    <ShortcutSettings v-if="showShortcuts" @close="showShortcuts = false" />
    <div v-if="batch" class="modal-overlay" @mousedown.self="batch = null">
      <section class="modal batch-dialog compact-dialog" role="dialog" aria-modal="true" aria-label="导入指令">
        <header class="modal-header"><h2>导入指令</h2><button class="icon-btn close-modal" aria-label="关闭导入" @click="batch = null"><Icon name="close" /></button></header>
        <div class="dialog-body"><label class="field"><span>指令<small>每行一条 · 每条 ≤10000 字符</small></span><CommandEditor v-model="batch.text" :catalog="catalog" :blocks="project.blocks" :entities="project.entities" :scoreboards="project.scoreboards" :resources="project.resources" :multiline="true" /></label><div class="field-row"><label class="field"><span>起点 X</span><input v-model.number="batch.x" type="number" /></label><label class="field"><span>起点 Z</span><input v-model.number="batch.z" type="number" /></label></div><div class="field-row"><label class="field"><span>延伸方向</span><select v-model="batch.facing"><option v-for="direction in directions" :key="direction" :value="direction">{{ directionNames[direction] }}</option></select></label><label class="field"><span>入口方块</span><select v-model="batch.root"><option value="impulse">脉冲命令方块</option><option value="repeat">循环命令方块</option></select></label></div></div>
        <footer class="modal-footer"><button class="btn secondary" @click="batch = null">取消导入</button><button class="btn primary" :disabled="!batch.text.trim()" @click="importBatch">生成命令链</button></footer>
      </section>
    </div>
    <div v-if="runConfig" class="modal-overlay" @mousedown.self="runConfig = null">
      <section class="modal run-dialog compact-dialog" role="dialog" aria-modal="true" aria-label="配置执行">
        <header class="modal-header"><h2>配置执行</h2><button class="icon-btn close-modal" aria-label="关闭配置" @click="runConfig = null"><Icon name="close" /></button></header>
        <form @submit.prevent="confirmRun"><div class="dialog-body">
          <label class="field"><span>执行方式</span><input value="本地指令算法" readonly /></label>
          <label class="field"><span>执行范围</span><input :value="`${runConfig.selectedOnly ? '所选' : '工程全部'}脉冲与循环入口（${runConfig.trigger_ids.length} 个）及后续命令链`" disabled /></label>
          <label class="field"><span>执行 Tick 数（正整数，无预设上限）</span><input v-model.number="runConfig.ticks" type="number" min="1" step="1" required autofocus /></label>
          <div class="tick-presets"><button v-for="value in [1, 20, 100, 1200, 10000]" :key="value" type="button" :class="{ active: runConfig.ticks === value }" @click="runConfig.ticks = value">{{ value }}</button></div>
          <div class="run-attributes"><span>执行结果</span><b>指令结果 · 性能估算</b><span>世界状态</span><b>本次执行重新初始化</b></div>
        </div><footer class="modal-footer"><button type="button" class="btn secondary" @click="runConfig = null">取消执行</button><button class="btn primary"><Icon name="play" :size="14" />开始执行</button></footer></form>
      </section>
    </div>
    <div v-if="showResults" class="modal-overlay results-overlay" @mousedown.self="showResults = false">
      <section class="modal results-dialog compact-dialog" role="dialog" aria-modal="true" aria-label="执行结果">
        <header class="modal-header"><h2>执行结果</h2><span class="result-estimate">本地执行 · 性能未校准</span><button class="icon-btn close-modal" aria-label="关闭结果" @click="showResults = false"><Icon name="close" /></button></header>
        <div v-if="resultStale" class="result-stale"><Icon name="info" :size="14" />工程已修改，当前显示上次执行结果。</div>
        <MetricsPanel :result="result" :blocks="lastRunProject?.blocks || project?.blocks || []" :catalog="catalog" @select="setSelection([$event]); showResults = false" @export="exportReport" />
      </section>
    </div>
    <div v-if="deleteTarget" class="modal-overlay" @mousedown.self="deleteTarget = null"><section class="modal confirm-dialog compact-dialog" role="dialog" aria-modal="true" aria-label="删除工程"><div class="dialog-body"><h2>删除工程</h2><p>删除「{{ deleteTarget.name }}」及其全部场景配置，此操作无法撤销。</p></div><footer class="modal-footer"><button class="btn secondary" @click="deleteTarget = null">取消删除</button><button class="btn danger-solid" @click="deleteProject">删除工程</button></footer></section></div>
    <div v-if="sceneDelete" class="modal-overlay" @mousedown.self="sceneDelete = null"><section class="modal confirm-dialog compact-dialog" role="dialog" aria-modal="true" aria-label="删除所选对象"><div class="dialog-body"><h2>删除所选对象</h2><p>删除 {{ sceneDelete.ids.length }} 个场景对象<span v-if="sceneDelete.references">，同时移除 {{ sceneDelete.references }} 条计分记录</span>。此操作无法撤销。</p></div><footer class="modal-footer"><button class="btn secondary" @click="sceneDelete = null">取消删除</button><button class="btn danger-solid" @click="applyRemoval(sceneDelete.ids)">删除所选对象</button></footer></section></div>
    <div v-if="context" class="context-menu compact-context" :style="{ left: context.x + 'px', top: context.y + 'px' }" @click.stop><button v-if="selectedBlocks.length" :disabled="running || (selection.length === 1 && selected?.type === 'chain')" @click="selection.length > 1 ? configureRun() : executeSelected()"><Icon name="play" :size="14" />{{ selection.length > 1 ? '执行所选入口' : '执行方块' }}</button><button v-if="selection.length === 1" @click="editContext"><Icon name="terminal" :size="14" />编辑{{ selectedLabel }}</button><button @click="rotate()"><Icon name="rotate" :size="14" />旋转{{ selectedLabel }}</button><button @click="duplicate()"><Icon name="copy" :size="14" />复制{{ selectedLabel }}</button><div class="context-separator"></div><button class="danger" @click="remove()"><Icon name="trash" :size="14" />删除{{ selectedLabel }}</button></div>
    <Transition name="toast"><div v-if="toast" class="toast" :class="toast.kind" role="status"><Icon :name="toast.kind === 'error' ? 'info' : toast.kind === 'info' ? 'info' : 'check'" :size="17" /><span>{{ toast.message }}</span><button class="icon-btn" aria-label="关闭通知" @click="toast = null"><Icon name="close" :size="14" /></button></div></Transition>
  </div>
</template>

<style scoped>
.run-progress{display:flex;flex-direction:column;align-items:center;gap:12px;max-width:440px;padding:24px;text-align:center}.run-progress strong{font-size:13px;font-weight:500}.run-progress small{font-size:11px;line-height:1.7;color:#7f938b}.run-progress .btn{margin-top:6px}
.structure-overlay-leave-active{transition:opacity .45s ease,backdrop-filter .45s ease}.structure-overlay-leave-to{opacity:0;backdrop-filter:blur(0)}
</style>
