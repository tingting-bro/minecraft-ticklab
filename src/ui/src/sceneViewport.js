// Keep spatial lookup independent of camera movement and command text edits.
export function spatialIndex(items, bounds, size = 16) {
  const buckets = new Map(), broad = []
  for (const item of items) {
    const box = bounds(item)
    const x1 = Math.floor(box.left / size), x2 = Math.floor(box.right / size)
    const z1 = Math.floor(box.top / size), z2 = Math.floor(box.bottom / size)
    const entry = { item, ...box }
    if ((x2 - x1 + 1) * (z2 - z1 + 1) > 256) { broad.push(entry); continue }
    for (let x = x1; x <= x2; x++) for (let z = z1; z <= z2; z++) {
      const key = `${x},${z}`
      if (!buckets.has(key)) buckets.set(key, [])
      buckets.get(key).push(entry)
    }
  }
  return {
    query(box) {
      const result = new Set()
      const include = entry => {
        if (entry.left <= box.right && entry.right >= box.left && entry.top <= box.bottom && entry.bottom >= box.top) result.add(entry.item)
      }
      const x1 = Math.floor(box.left / size), x2 = Math.floor(box.right / size)
      const z1 = Math.floor(box.top / size), z2 = Math.floor(box.bottom / size)
      if ((x2 - x1 + 1) * (z2 - z1 + 1) > buckets.size) {
        for (const entries of buckets.values()) for (const entry of entries) include(entry)
      } else {
        for (let x = x1; x <= x2; x++) for (let z = z1; z <= z2; z++) for (const entry of buckets.get(`${x},${z}`) || []) include(entry)
      }
      for (const entry of broad) include(entry)
      return [...result]
    },
  }
}

export const objectBounds = item => ({ left: item.x - 1, top: item.z - 1, right: item.x + 1, bottom: item.z + 1 })

export function connectionBounds({ from, to }) {
  const bend = Math.max(1, Math.abs(to.x - from.x) * .25)
  return { left: Math.min(from.x, to.x) - bend, right: Math.max(from.x, to.x) + bend + 1,
    top: Math.min(from.z, to.z) - 1, bottom: Math.max(from.z, to.z) + 1 }
}

export function sceneCells(blocks, entities) {
  const cells = new Map(), offsets = new Map()
  for (const item of [...blocks, ...entities]) {
    const key = `${Math.floor(item.x)},${Math.floor(item.z)}`
    if (!cells.has(key)) cells.set(key, [])
    cells.get(key).push(item)
  }
  for (const items of cells.values()) {
    const actors = items.filter(item => item.kind)
    actors.forEach((item, index) => {
      const angle = index * 2.399963229728653, radius = actors.length > 1 ? Math.min(.22, .09 * Math.sqrt(index)) : 0
      offsets.set(item.id, { x: Math.cos(angle) * radius, z: Math.sin(angle) * radius })
    })
  }
  return { cells, offsets }
}
