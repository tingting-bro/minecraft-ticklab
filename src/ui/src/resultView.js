const contains = (text, query) => !query.trim() || text.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())
const inRange = (value, minimum, maximum) => (minimum === '' || value >= Number(minimum)) && (maximum === '' || value <= Number(maximum))

export function filterLogs(logs, filters, blocks) {
  return logs.filter(item =>
    contains(`${item.command} ${item.output} ${blocks.get(item.block_id)?.label || ''}`, filters.query) &&
    (!filters.status || item.status === filters.status) &&
    (!filters.type || blocks.get(item.block_id)?.type === filters.type) &&
    inRange(item.tick, filters.from, filters.to))
}

export function filterCosts(costs, filters, blocks) {
  return costs.filter(item => {
    const block = blocks.get(item.block_id)
    return contains(`${block?.command || ''} ${block?.label || ''}`, filters.query) &&
      (!filters.type || block?.type === filters.type) &&
      inRange(item.total_ms, filters.minimum, filters.maximum)
  }).sort((a, b) => b[filters.sort] - a[filters.sort] || a.block_id.localeCompare(b.block_id))
}

export function timelineGeometry(timeline, width) {
  const left = 62, right = Math.max(100, width - 20), top = 20, bottom = 220
  const scale = Math.max(0.1, ...timeline.map(item => item.mspt)) * 1.15
  const points = timeline.map((item, index) => [left + index * (right - left) / Math.max(1, timeline.length - 1), bottom - item.mspt / scale * (bottom - top)])
  const line = points.map(([x, y], index) => `${index ? 'L' : 'M'}${x.toFixed(2)},${y.toFixed(2)}`).join(' ')
  return { left, right, top, bottom, scale, line, points, area: points.length ? `${line} L${points.at(-1)[0]},${bottom} L${left},${bottom} Z` : '' }
}

export function timelineIndexAtX(chart, x) {
  if (!chart.points.length || !Number.isFinite(x)) return null
  const fraction = (x - chart.left) / (chart.right - chart.left)
  return Math.max(0, Math.min(chart.points.length - 1, Math.round(fraction * (chart.points.length - 1))))
}
