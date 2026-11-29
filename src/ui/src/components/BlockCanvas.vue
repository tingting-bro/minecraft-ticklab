<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import BlockSprite from './BlockSprite.vue'
import Icon from './Icon.vue'
import { types } from '../lib'
import { selectedInRect, selectionAfterClick } from '../sceneSelection'
import { sceneConnections } from '../structureImport'
import { spatialIndex, objectBounds, connectionBounds, sceneCells } from '../sceneViewport'

const props = defineProps({ blocks: Array, entities: Array, viewport: Object, selectedIds: Array, placement: String, arriving: Boolean })
const emit = defineEmits(['select', 'select-many', 'move-selection', 'place', 'viewport', 'context', 'edit-block', 'edit-entity', 'cancel-placement'])
const canvas = ref(null), drawing = ref(null), dims = ref({ width: 600, height: 500 }), hover = ref(null), grabbing = ref(false)
const rectangle = ref(null), preview = ref(null)
const unit = computed(() => 60 * props.viewport.zoom), view = computed(() => props.viewport)
const selectedSet = computed(() => new Set(props.selectedIds))
const previewSet = computed(() => new Set(preview.value?.ids || []))
const detailed = computed(() => unit.value >= 32)
const blockIndex = computed(() => spatialIndex(props.blocks, objectBounds))
const entityIndex = computed(() => spatialIndex(props.entities, objectBounds))
const cells = computed(() => sceneCells(props.blocks, props.entities))
const byId = computed(() => new Map([...props.blocks, ...props.entities].map(item => [item.id, item])))
const graph = computed(() => sceneConnections(props.blocks))
const lineIndex = computed(() => spatialIndex(graph.value, connectionBounds))
const selectedLines = computed(() => graph.value.filter(line => selectedSet.value.has(line.from.id) || selectedSet.value.has(line.to.id)))
const visibleRect = computed(() => ({ left: -view.value.x / unit.value - 2, top: -view.value.y / unit.value - 2,
  right: (dims.value.width - view.value.x) / unit.value + 2, bottom: (dims.value.height - view.value.y) / unit.value + 2 }))
function visibleItems(index) {
  const box = visibleRect.value, items = index.query(box)
  if (!preview.value) return items
  const shifted = { left: box.left - preview.value.dx, right: box.right - preview.value.dx, top: box.top - preview.value.dz, bottom: box.bottom - preview.value.dz }
  return [...new Set([...items, ...index.query(shifted).filter(item => previewSet.value.has(item.id))])]
}
const visibleBlocks = computed(() => visibleItems(blockIndex.value))
const visibleEntities = computed(() => visibleItems(entityIndex.value))
const visibleLines = computed(() => [...new Set([...lineIndex.value.query(visibleRect.value), ...(preview.value ? selectedLines.value : [])])])
const layerStyle = computed(() => ({ transform: `translate(${view.value.x}px, ${view.value.y}px) scale(${view.value.zoom})` }))
const ruler = computed(() => {
  const values = [], first = Math.floor(-view.value.x / unit.value)
  for (let x = first; x < first + dims.value.width / unit.value + 2; x++) if (x % 2 === 0) values.push({ value: x, left: view.value.x + (x + .5) * unit.value })
  return values
})
const selectionBox = computed(() => rectangle.value && ({ left: Math.min(rectangle.value.x1, rectangle.value.x2) + 'px', top: Math.min(rectangle.value.y1, rectangle.value.y2) + 'px', width: Math.abs(rectangle.value.x2 - rectangle.value.x1) + 'px', height: Math.abs(rectangle.value.y2 - rectangle.value.y1) + 'px' }))
const placementName = computed(() => types[props.placement]?.name || (props.placement === 'player' ? '玩家' : '实体'))
const stacked = computed(() => {
  const item = byId.value.get(props.selectedIds.at(-1))
  return item ? cells.value.cells.get(`${Math.floor(item.x)},${Math.floor(item.z)}`) || [] : []
})
let drag = null, observer, holdTimer, moveFrame, paintFrame, pendingMove
function point(event) { const box = canvas.value.getBoundingClientRect(); return { x: event.clientX - box.left, y: event.clientY - box.top } }
function cell(event) { const p = point(event); return { x: Math.floor((p.x - view.value.x) / unit.value), z: Math.floor((p.y - view.value.y) / unit.value) } }
function displayCell(item) {
  const offset = previewSet.value.has(item.id) ? preview.value : { dx: 0, dz: 0 }
  return { x: item.x + offset.dx, z: item.z + offset.dz }
}
function pos(item, actor = false) {
  const p = displayCell(item), offset = actor ? cells.value.offsets.get(item.id) : null
  return { transform: `translate(${(p.x + (offset?.x || 0)) * 60}px, ${(p.z + (offset?.z || 0)) * 60}px)${actor ? ' translate(-50%, -50%)' : ''}` }
}
function hit(event) {
  const id = event.target.closest('[data-scene-id]')?.dataset.sceneId
  if (id) return byId.value.get(id)
  if (detailed.value) return null
  const p = cell(event)
  return cells.value.cells.get(`${p.x},${p.z}`)?.find(item => !item.kind) || null
}
function activateRectangle() {
  if (!drag || drag.mode === 'pan' || props.placement || drag.moved) return
  drag.mode = 'rect'; preview.value = null; grabbing.value = false
  const p = point({ clientX: drag.sx, clientY: drag.sy })
  rectangle.value = { x1: p.x, y1: p.y, x2: p.x, y2: p.y }
}
function start(event) {
  if (event.target.closest('button, select, .canvas-stack') || ![0, 1, 2].includes(event.button)) return
  event.preventDefault(); canvas.value.focus(); clearTimeout(holdTimer)
  const item = hit(event), pan = event.button !== 0
  const additive = event.ctrlKey || event.metaKey || event.shiftKey
  const toggle = event.ctrlKey || event.metaKey, add = event.shiftKey && !toggle
  let ids = [...props.selectedIds]
  if (item && !pan && !props.placement) {
    ids = selectionAfterClick(ids, item.id, { toggle, add, preserve: !additive })
    emit('select', { id: item.id, toggle, add, preserve: !additive })
    if (toggle && !ids.includes(item.id)) ids = []
  }
  drag = { sx: event.clientX, sy: event.clientY, vx: view.value.x, vy: view.value.y, item: pan || props.placement ? null : item,
    contextId: item?.id, ids, moved: false, button: event.button, additive, mode: pan ? 'pan' : 'pending' }
  if (!pan && !props.placement) {
    if (event.shiftKey && !item) activateRectangle()
    else holdTimer = setTimeout(activateRectangle, 300)
  }
  window.addEventListener('pointermove', queueMove); window.addEventListener('pointerup', finish, { once: true })
  window.addEventListener('pointercancel', cancelDrag, { once: true }); window.addEventListener('blur', cancelDrag, { once: true })
}
function queueMove(event) {
  pendingMove = event
  if (!moveFrame) moveFrame = requestAnimationFrame(() => { moveFrame = 0; if (pendingMove) move(pendingMove) })
}
function move(event) {
  if (!drag) return
  const dx = event.clientX - drag.sx, dy = event.clientY - drag.sy
  if (Math.abs(dx) + Math.abs(dy) > 4) {
    drag.moved = true; clearTimeout(holdTimer)
    if (drag.mode === 'pending') {
      drag.mode = drag.item ? 'item' : 'rect'
      const p = point({ clientX: drag.sx, clientY: drag.sy })
      rectangle.value = drag.mode === 'rect' ? { x1: p.x, y1: p.y, x2: p.x, y2: p.y } : null
    }
  }
  if (drag.mode === 'rect') {
    const p = point(event); rectangle.value = { ...rectangle.value, x2: p.x, y2: p.y }; return
  }
  if (!drag.moved) return
  if (drag.mode === 'item') { preview.value = { ids: drag.ids, dx: Math.round(dx / unit.value), dz: Math.round(dy / unit.value) }; return }
  grabbing.value = true
  emit('viewport', { ...view.value, x: drag.vx + dx, y: drag.vy + dy })
}
function cancelDrag() {
  clearTimeout(holdTimer); cancelAnimationFrame(moveFrame); moveFrame = 0; pendingMove = null
  drag = null; preview.value = null; rectangle.value = null; hover.value = null; grabbing.value = false
  window.removeEventListener('pointermove', queueMove); window.removeEventListener('pointerup', finish)
  window.removeEventListener('pointercancel', cancelDrag); window.removeEventListener('blur', cancelDrag)
}
function finish(event) {
  if (!drag) return
  if (pendingMove) move(pendingMove)
  if (event.clientX !== drag.sx || event.clientY !== drag.sy) move(event)
  clearTimeout(holdTimer)
  if (drag.button === 2 && !drag.moved) emit('context', event, drag.contextId || null)
  else if (drag.mode === 'rect' && rectangle.value) {
    const r = rectangle.value
    const ids = selectedInRect({ blocks: props.blocks, entities: props.entities }, { x1: (r.x1 - view.value.x) / unit.value, z1: (r.y1 - view.value.y) / unit.value, x2: (r.x2 - view.value.x) / unit.value, z2: (r.y2 - view.value.y) / unit.value })
    emit('select-many', { ids, additive: drag.additive })
  } else if (drag.mode === 'item' && preview.value) emit('move-selection', preview.value)
  else if (drag.item && !drag.additive) emit('select', { id: drag.item.id, toggle: false, preserve: false })
  else if (!drag.moved && drag.button === 0) { if (props.placement) emit('place', props.placement, cell(event)); else if (!drag.item) emit('select-many', { ids: [], additive: false }) }
  cancelDrag()
}
function edit(event) {
  if (props.placement || event.target.closest('button, select, .canvas-stack')) return
  const item = hit(event)
  if (item) emit(item.kind ? 'edit-entity' : 'edit-block', item.id)
}
function drop(event) {
  const type = event.dataTransfer.getData('application/ticklab-block')
  if (types[type] || ['entity', 'player'].includes(type)) emit('place', type, cell(event))
  hover.value = null
}
function zoom(delta, event) {
  const old = view.value.zoom, next = Math.min(1.6, Math.max(.1, Math.round((old + delta) * 100) / 100))
  const anchor = event ? point(event) : { x: dims.value.width / 2, y: dims.value.height / 2 }
  emit('viewport', { x: anchor.x - (anchor.x - view.value.x) * next / old, y: anchor.y - (anchor.y - view.value.y) * next / old, zoom: next })
}
function fit(ids = null, candidates = null) {
  const selected = ids ? new Set(ids) : null
  const objects = (candidates || [...props.blocks, ...props.entities]).filter(item => !selected || selected.has(item.id))
  if (!objects.length) return emit('viewport', { x: 100, y: 100, zoom: 1 })
  let minX = Infinity, minZ = Infinity, maxX = -Infinity, maxZ = -Infinity
  for (const item of objects) { minX = Math.min(minX, item.x - .5); minZ = Math.min(minZ, item.z - .5); maxX = Math.max(maxX, item.x + 1); maxZ = Math.max(maxZ, item.z + 1) }
  const zoom = Math.min(1.2, Math.max(.1, Math.min((dims.value.width - 160) / ((maxX - minX) * 60), (dims.value.height - 140) / ((maxZ - minZ) * 60))))
  emit('viewport', { x: (dims.value.width - (minX + maxX) * 60 * zoom) / 2, y: (dims.value.height - (minZ + maxZ) * 60 * zoom) / 2, zoom })
}
function paint() {
  if (!drawing.value) return
  const ctx = drawing.value.getContext('2d'), ratio = Math.min(window.devicePixelRatio || 1, 2)
  const width = Math.round(dims.value.width * ratio), height = Math.round(dims.value.height * ratio)
  if (drawing.value.width !== width || drawing.value.height !== height) { drawing.value.width = width; drawing.value.height = height }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0); ctx.clearRect(0, 0, dims.value.width, dims.value.height)
  ctx.translate(view.value.x, view.value.y); ctx.scale(unit.value, unit.value)
  ctx.strokeStyle = '#749b8e'; ctx.lineWidth = .05; ctx.lineCap = 'round'; ctx.beginPath()
  for (const { from, to } of visibleLines.value) {
    const a = displayCell(from), b = displayCell(to)
    if (Math.abs(a.x - b.x) + Math.abs(a.z - b.z) !== 1) continue
    ctx.moveTo(a.x + .5, a.z + .5); ctx.lineTo(b.x + .5, b.z + .5)
  }
  ctx.stroke(); ctx.setLineDash([.1, .067]); ctx.beginPath()
  for (const { from, to } of visibleLines.value) {
    const a = displayCell(from), b = displayCell(to)
    if (Math.abs(a.x - b.x) + Math.abs(a.z - b.z) === 1) continue
    const bend = Math.max(1, Math.abs(b.x - a.x) * .25)
    ctx.moveTo(a.x + .5, a.z + .5); ctx.bezierCurveTo(a.x + .5 + bend, a.z - .5, b.x + .5 - bend, b.z - .5, b.x + .5, b.z + .5)
  }
  ctx.stroke(); ctx.setLineDash([])
  if (detailed.value) return
  const rotations = { east: 0, south: Math.PI / 2, west: Math.PI, north: -Math.PI / 2 }
  for (const item of visibleBlocks.value) {
    const p = displayCell(item), selected = selectedSet.value.has(item.id)
    if (selected) { ctx.fillStyle = '#2c9c8320'; ctx.fillRect(p.x, p.z, 1, 1); ctx.strokeStyle = '#2c9c83'; ctx.lineWidth = .045; ctx.strokeRect(p.x + .02, p.z + .02, .96, .96) }
    ctx.fillStyle = { impulse: '#cf9d65', chain: '#6bad93', repeat: '#a38abd' }[item.type]; ctx.fillRect(p.x + .15, p.z + .15, .7, .7)
    if (unit.value >= 12) {
      ctx.save(); ctx.translate(p.x + .5, p.z + .5); ctx.rotate(rotations[item.facing]); ctx.strokeStyle = '#fff'; ctx.lineWidth = .07
      ctx.beginPath(); ctx.moveTo(-.2, 0); ctx.lineTo(.2, 0); ctx.moveTo(.04, -.15); ctx.lineTo(.2, 0); ctx.lineTo(.04, .15); ctx.stroke(); ctx.restore()
    }
    if (!item.always_active && !item.powered) { ctx.fillStyle = '#66736d'; ctx.fillRect(p.x + .77, p.z + .08, .12, .12) }
  }
}
function schedulePaint() { cancelAnimationFrame(paintFrame); paintFrame = requestAnimationFrame(paint) }
watch([view, dims, visibleBlocks, visibleLines, selectedSet, preview, detailed], schedulePaint, { flush: 'post' })
watch(() => props.blocks, schedulePaint, { deep: true, flush: 'post' })
async function whenReady() { await nextTick(); return new Promise(resolve => requestAnimationFrame(() => { paint(); resolve() })) }
function handleKey(event) { if (event.key === 'Escape' && !event.isComposing) cancelDrag() }
defineExpose({ fit, cancelDrag, whenReady })
onMounted(() => { observer = new ResizeObserver(items => { dims.value = { width: items[0].contentRect.width, height: items[0].contentRect.height } }); observer.observe(canvas.value); window.addEventListener('keydown', handleKey); schedulePaint() })
onBeforeUnmount(() => { observer?.disconnect(); cancelDrag(); cancelAnimationFrame(paintFrame); window.removeEventListener('keydown', handleKey) })
</script>
<template>
  <div ref="canvas" class="canvas" tabindex="0" aria-label="二维场景画布" :class="{ grabbing, placing: placement }" :style="{ backgroundSize: `${unit}px ${unit}px`, backgroundPosition: `${view.x}px ${view.y}px` }" @pointerdown="start" @dblclick="edit" @wheel.prevent="zoom($event.deltaY > 0 ? -.08 : .08, $event)" @dragover.prevent="hover = cell($event)" @dragleave="hover = null" @drop.prevent="drop" @contextmenu.prevent @pointermove="placement && !drag && (hover = cell($event))" @pointerleave="!drag && (hover = null)">
    <canvas ref="drawing" class="canvas-drawing" aria-hidden="true"></canvas>
    <div class="canvas-world" :style="layerStyle">
      <template v-if="detailed"><div v-for="item in visibleBlocks" :key="item.id" v-memo="[item.x, item.z, item.type, item.facing, item.conditional, item.always_active, item.powered, item.command, item.structure_source, selectedSet.has(item.id), selectedIds.length === 1, previewSet.has(item.id) ? preview : null]" class="canvas-block" :data-scene-id="item.id" :class="{ selected: selectedSet.has(item.id), conditional: item.conditional }" :style="pos(item)" role="button" tabindex="0" :aria-label="`${types[item.type].name} ${item.command || '空指令'} 坐标 ${item.x},${item.z}`" :title="item.structure_source ? `结构原始坐标 ${item.structure_source.position.join(', ')} · ${item.command}` : item.command" @keydown.enter="emit('edit-block', item.id)">
        <BlockSprite :type="item.type" :facing="item.facing" :conditional="item.conditional" :size="44" /><span v-if="!item.always_active && !item.powered" class="inactive-dot" aria-label="未接入红石信号"></span><span v-if="selectedSet.has(item.id) && selectedIds.length === 1" class="selection-coordinate">{{ item.x }}, {{ item.z }}</span>
      </div></template>
      <div v-for="actor in visibleEntities" :key="actor.id" class="canvas-actor" :data-scene-id="actor.id" :class="[actor.kind, { selected: selectedSet.has(actor.id) }]" :style="pos(actor, true)" role="button" tabindex="0" :aria-label="`${actor.kind === 'player' ? '玩家' : '实体'} ${actor.name || actor.entity_type} 数量 ${actor.count} 坐标 ${actor.x},${actor.z}`" @keydown.enter="emit('edit-entity', actor.id)">
        <div class="actor-token"><span class="actor-heading" :style="{ transform: `rotate(${actor.yaw + 180}deg)` }"></span><span class="actor-head-heading" :style="{ transform: `rotate(${actor.head_yaw + 180}deg)` }"></span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><template v-if="actor.kind === 'player'"><circle cx="12" cy="8" r="3"/><path d="M6 20v-3a6 6 0 0 1 12 0v3"/></template><template v-else><circle cx="12" cy="8" r="3"/><path d="M12 11v7M6 13h12M8 21l4-4 4 4"/></template></svg><span class="actor-count">×{{ actor.count }}</span></div>
      </div>
    </div>
    <div class="canvas-ruler"><span v-for="tick in ruler" :key="tick.value" :style="{ left: tick.left + 'px' }">{{ tick.value }}</span></div>
    <div class="canvas-label">Y = {{ $attrs['world-y'] }}</div>
    <div v-if="hover && placement" class="drop-preview" :class="{ occupied: types[placement] && cells.cells.get(`${hover.x},${hover.z}`)?.some(item => !item.kind) }" :style="{ left: view.x + hover.x * unit + 3 + 'px', top: view.y + hover.z * unit + 3 + 'px', width: unit - 6 + 'px', height: unit - 6 + 'px' }"></div>
    <div v-if="selectionBox" class="scene-selection-box" :style="selectionBox"></div>
    <div v-if="stacked.length > 1" class="canvas-stack"><span>此格 {{ stacked.length }} 个对象</span><select aria-label="选择同一格的对象" :value="selectedIds.at(-1)" @change="emit('select', { id: $event.target.value })"><option v-for="item in stacked" :key="item.id" :value="item.id">{{ item.kind ? (item.name || item.entity_type) : `${types[item.type].short} · ${item.label || item.command || '空指令'}` }}{{ item.kind ? ` · Y=${item.y}` : '' }}</option></select><button @click="emit('select-many', { ids: stacked.map(item => item.id) })">全选此格</button></div>
    <div v-if="placement" class="placement-hint"><BlockSprite v-if="types[placement]" :type="placement" :size="21" /><Icon v-else name="target" :size="18" />{{ placementName }}<button @click="emit('cancel-placement')">取消放置</button></div>
    <div class="canvas-bottom"><div class="zoom-control"><button aria-label="缩小画布" @click="zoom(-.1)"><Icon name="minus" :size="15" /></button><span>{{ Math.round(view.zoom * 100) }}%</span><button aria-label="放大画布" @click="zoom(.1)"><Icon name="plus" :size="15" /></button><b></b><button aria-label="适应画布" @click="fit()"><Icon name="target" :size="16" /></button></div></div>
  </div>
</template>
<style scoped>
.canvas{cursor:default}.canvas-drawing{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}.canvas-world{position:absolute;left:0;top:0;transform-origin:0 0;will-change:transform;pointer-events:none}.canvas-world .canvas-block,.canvas-world .canvas-actor{left:0;top:0;width:60px;height:60px;will-change:auto}.canvas-world .canvas-block{pointer-events:auto}.canvas-world .actor-token{width:33.6px;height:33.6px}.canvas-stack{position:absolute;bottom:57px;left:15px;z-index:8;display:flex;align-items:center;gap:8px;padding:7px 9px;border:1px solid #d8e6df;border-radius:6px;background:#fffffff5;font-size:10px;color:#658875;max-width:calc(100% - 30px)}.canvas-stack select{font-size:11px;max-width:250px;min-width:80px;padding:4px}.canvas-stack button{font-size:10px;white-space:nowrap;color:#258d77}.canvas-stack>span{white-space:nowrap}
</style>
