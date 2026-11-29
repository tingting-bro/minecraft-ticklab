import { clone, vectors } from './lib.js'

export function mergeStructure(project, imported) {
  if (!imported.length) throw new Error('结构中没有命令方块')
  const existing = [...project.blocks, ...project.entities]
  let minX = Infinity, minZ = Infinity, existingMaxX = -Infinity, existingMinZ = Infinity
  for (const item of imported) { minX = Math.min(minX, item.x); minZ = Math.min(minZ, item.z) }
  for (const item of existing) { existingMaxX = Math.max(existingMaxX, item.x); existingMinZ = Math.min(existingMinZ, item.z) }
  const dx = (existing.length ? Math.ceil(existingMaxX) + 4 : 0) - minX
  const dz = (existing.length ? Math.floor(existingMinZ) : 0) - minZ
  const ids = new Set(existing.map(item => item.id)), cells = new Set(project.blocks.map(item => `${item.x},${item.z}`))
  const blocks = imported.map(item => {
    const next = { ...clone(item), x: item.x + dx, z: item.z + dz }
    if (ids.has(next.id)) throw new Error('导入结构的方块 ID 重复')
    ids.add(next.id)
    if (![next.x, next.z].every(value => Number.isInteger(value) && Math.abs(value) <= 30000000)) throw new Error('导入后的画布坐标超出范围')
    if (cells.has(`${next.x},${next.z}`)) throw new Error('导入结构与现有命令方块重叠')
    cells.add(`${next.x},${next.z}`)
    return next
  })
  return blocks
}

export function sceneConnections(blocks) {
  const byId = new Map(blocks.map(item => [item.id, item]))
  const byCell = new Map(blocks.map(item => [`${item.x},${item.z}`, item]))
  return blocks.flatMap(from => {
    const vector = vectors[from.facing]
    const to = from.structure_source ? byId.get(from.structure_source.next_id) : byCell.get(`${from.x + vector[0]},${from.z + vector[1]}`)
    return to?.type === 'chain' ? [{ from, to }] : []
  })
}
