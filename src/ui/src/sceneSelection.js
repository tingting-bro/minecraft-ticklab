import { clone as copy } from './lib.js'
import { metadataBytes, SCENE_LIMITS } from './sceneData.js'

export function allSceneIds(project) { return [...project.blocks, ...project.entities].map(item => item.id) }
export function toggleSelection(current, id) { return current.includes(id) ? current.filter(value => value !== id) : [...current, id] }
export function selectionAfterClick(current, id, { toggle = false, add = false, preserve = false } = {}) {
  if (!id) return []
  if (toggle) return toggleSelection(current, id)
  if (add) return [...new Set([...current, id])]
  return preserve && current.includes(id) ? [...current] : [id]
}
export function selectedInRect(project, rect) {
  const left = Math.min(rect.x1, rect.x2), right = Math.max(rect.x1, rect.x2)
  const top = Math.min(rect.z1, rect.z2), bottom = Math.max(rect.z1, rect.z2)
  const intersects = (x1, z1, x2, z2) => x1 <= right && x2 >= left && z1 <= bottom && z2 >= top
  return [
    ...project.blocks.filter(item => intersects(item.x, item.z, item.x + 1, item.z + 1)),
    ...project.entities.filter(item => intersects(item.x - .25, item.z - .25, item.x + .25, item.z + .25)),
  ].map(item => item.id)
}

export function cleanScoreReferences(scoreboards, entities) {
  const groups = new Map(entities.map(item => [item.id, item]))
  return scoreboards.map(board => ({ ...board, entries: board.entries.filter(entry => entry.holder_type !== 'entity' || (groups.has(entry.actor_id) && entry.instance >= 0 && entry.instance < groups.get(entry.actor_id).count)) }))
}

export function countScoreReferences(scoreboards, ids) {
  const selected = new Set(ids)
  return scoreboards.reduce((total, board) => total + board.entries.filter(entry => entry.holder_type === 'entity' && selected.has(entry.actor_id)).length, 0)
}

function checkPosition(item) {
  if (![item.x, item.z].every(value => Number.isFinite(value) && Math.abs(value) <= 30000000)) throw new Error('坐标超出范围')
}
function checkLimits(project) {
  if (project.entities.length > SCENE_LIMITS.groups) throw new Error('实体与玩家不能超过 2000 组')
  if (project.entities.reduce((total, item) => total + Number(item.count), 0) > SCENE_LIMITS.instances) throw new Error('实体与玩家总数不能超过 12000')
  if (project.scoreboards.reduce((total, board) => total + board.entries.length, 0) > SCENE_LIMITS.records) throw new Error('计分记录不能超过 50000 条')
  if (project.entities.reduce((total, item) => total + metadataBytes(item) * item.count, 0) > SCENE_LIMITS.metadata) throw new Error('展开后的实体元数据不能超过 32 MiB')
  const ids = allSceneIds(project)
  if (new Set(ids).size !== ids.length) throw new Error('场景对象 ID 不能重复')
}

export function moveScene(project, ids, dx, dz) {
  if (!Number.isInteger(dx) || !Number.isInteger(dz)) throw new Error('移动偏移必须是整数格')
  const selected = new Set(ids)
  const occupied = new Set(project.blocks.filter(item => !selected.has(item.id)).map(item => `${item.x},${item.z}`))
  const blocks = project.blocks.map(item => {
    if (!selected.has(item.id)) return item
    const next = { ...item, x: item.x + dx, z: item.z + dz }
    checkPosition(next)
    if (occupied.has(`${next.x},${next.z}`)) throw new Error('目标格子已有命令方块，整组未移动')
    return next
  })
  const entities = project.entities.map(item => {
    if (!selected.has(item.id)) return item
    const next = { ...item, x: item.x + dx, z: item.z + dz }
    checkPosition(next)
    return next
  })
  return { blocks, entities }
}

export function removeScene(project, ids) {
  const selected = new Set(ids)
  const entities = project.entities.filter(item => !selected.has(item.id))
  const blocks = project.blocks.filter(item => !selected.has(item.id)).map(item => item.structure_source ? {
    ...item, structure_source: { ...item.structure_source,
      next_id: selected.has(item.structure_source.next_id) ? null : item.structure_source.next_id,
      condition_id: selected.has(item.structure_source.condition_id) ? null : item.structure_source.condition_id },
  } : item)
  return { blocks, entities, scoreboards: cleanScoreReferences(project.scoreboards, entities) }
}

export function duplicateScene(project, ids, dx, dz, idFactory = () => crypto.randomUUID()) {
  if (!Number.isInteger(dx) || !Number.isInteger(dz)) throw new Error('复制偏移必须是整数格')
  const selected = new Set(ids), usedIds = new Set(allSceneIds(project)), actorMap = new Map()
  const nextId = () => {
    for (let attempt = 0; attempt < 100; attempt++) { const id = idFactory(); if (!usedIds.has(id)) { usedIds.add(id); return id } }
    throw new Error('无法分配新的场景 ID')
  }
  const occupied = new Set(project.blocks.map(item => `${item.x},${item.z}`))
  const blockMap = new Map()
  const copiedBlocks = project.blocks.filter(item => selected.has(item.id)).map(item => {
    const next = { ...copy(item), id: nextId(), x: item.x + dx, z: item.z + dz }
    checkPosition(next)
    if (occupied.has(`${next.x},${next.z}`)) throw new Error('目标格子已有命令方块')
    blockMap.set(item.id, next.id)
    return next
  })
  for (const item of copiedBlocks) if (item.structure_source) {
    item.structure_source.next_id = blockMap.get(item.structure_source.next_id) || null
    item.structure_source.condition_id = blockMap.get(item.structure_source.condition_id) || null
  }
  const copiedEntities = project.entities.filter(item => selected.has(item.id)).map(item => {
    const next = { ...copy(item), id: nextId(), x: item.x + dx, z: item.z + dz }
    checkPosition(next); actorMap.set(item.id, next.id)
    return next
  })
  const scoreboards = project.scoreboards.map(board => ({ ...board, entries: [...board.entries, ...board.entries.filter(entry => entry.holder_type === 'entity' && actorMap.has(entry.actor_id)).map(entry => ({ ...copy(entry), actor_id: actorMap.get(entry.actor_id) }))] }))
  const result = { blocks: [...project.blocks, ...copiedBlocks], entities: [...project.entities, ...copiedEntities], scoreboards }
  checkLimits(result)
  return { ...result, copiedIds: [...copiedBlocks, ...copiedEntities].map(item => item.id) }
}
