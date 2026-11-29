import { clone } from './lib.js'

export const SCENE_LIMITS = Object.freeze({ groups: 2000, instances: 12000, objectives: 512, records: 50000, groupMetadata: 256 * 1024, metadata: 32 * 1024 * 1024 })
export const EQUIPMENT_SLOTS = Object.freeze([
  { key: 'head', label: '头部' }, { key: 'chest', label: '胸部' }, { key: 'legs', label: '腿部' },
  { key: 'feet', label: '脚部' }, { key: 'mainhand', label: '主手' }, { key: 'offhand', label: '副手' },
])
export const COMMON_ENTITY_TYPES = Object.freeze(['armor_stand', 'zombie', 'skeleton', 'creeper', 'cow', 'pig', 'sheep', 'chicken', 'villager', 'item', 'boat', 'minecart'].map(name => `minecraft:${name}`))
const copy = value => {
  if (!finiteJson(value)) throw new Error('数据需要是可序列化的有限 JSON')
  return clone(value)
}
const fail = message => { throw new Error(message) }
function text(value, label, max, required = false) {
  if (typeof value !== 'string') fail(`${label}必须是文本`)
  if ((required && !value.trim()) || value.length > max) fail(`${label}${required ? '需要 1' : '最多 '}${required ? `–${max}` : max} 个字符`)
  return value
}
function number(value, label, min, max, integer = false) {
  if (value === '' || value === null || typeof value === 'boolean') fail(`${label}需要填写数值`)
  const result = Number(value)
  if (!Number.isFinite(result) || result < min || result > max || (integer && !Number.isInteger(result))) fail(`${label}需要是 ${min}–${max} 范围内的${integer ? '整数' : '数值'}`)
  return result
}
function finiteJson(value) {
  if (typeof value === 'number' && !Number.isFinite(value)) return false
  if (Array.isArray(value)) return value.every(finiteJson)
  if (value && typeof value === 'object') return Object.values(value).every(finiteJson)
  return value === null || ['string', 'number', 'boolean', 'object'].includes(typeof value)
}
function object(value, label) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || !finiteJson(value)) fail(`${label}需要是包含有限数值的 JSON 对象`)
  return value
}
export function parseJsonObject(value, label = 'JSON') {
  let parsed
  try { parsed = JSON.parse(value.trim() || '{}') } catch { fail(`${label}的 JSON 格式无效`) }
  return object(parsed, label)
}
function resourceId(value, label) {
  const result = text(value, label, 100, true).trim()
  const qualified = result.includes(':') ? result : `minecraft:${result}`
  if (!/^[a-z0-9_.-]+:[a-z0-9_./-]+$/.test(qualified) || qualified.length > 100) fail(`${label}需要是有效的 namespace:id`)
  return qualified
}
export function createEntityDraft(source = {}) {
  return { id: crypto.randomUUID(), kind: 'entity', entity_type: 'minecraft:armor_stand', name: '', count: 1, x: 0, y: 64, z: 0, yaw: 0, pitch: 0, head_yaw: 0, head_pitch: 0, tags: [], equipment: {}, nbt: {}, ...copy(source) }
}
export function metadataBytes(entity) {
  const equipment = Object.fromEntries(Object.entries(entity.equipment ?? {}).filter(([, item]) => item !== null))
  return new TextEncoder().encode(JSON.stringify({ equipment, nbt: entity.nbt ?? {} })).length
}
export function validateEntity(source, entities = []) {
  const result = createEntityDraft(source)
  if (!/^[A-Za-z0-9_-]{1,100}$/.test(result.id)) fail('实体 ID 需要是 1–100 位字母、数字、下划线或连字符')
  if (!['entity', 'player'].includes(result.kind)) fail('实体种类无效')
  result.name = text(result.name, '名称', 100)
  result.entity_type = resourceId(result.entity_type, '实体类型')
  if ((result.kind === 'player') !== (result.entity_type === 'minecraft:player')) fail('玩家组需要使用 minecraft:player，普通实体组不能使用玩家类型')
  result.count = number(result.count, '数量', 1, SCENE_LIMITS.instances, true)
  for (const axis of ['x', 'z']) result[axis] = number(result[axis], `${axis.toUpperCase()} 坐标`, -30000000, 30000000)
  result.y = number(result.y, 'Y 坐标', -30000000, 30000000)
  for (const key of ['yaw', 'head_yaw']) result[key] = number(result[key], key === 'yaw' ? '身体水平角' : '头部水平角', -360, 360)
  for (const key of ['pitch', 'head_pitch']) result[key] = number(result[key], key === 'pitch' ? '身体俯仰角' : '头部俯仰角', -90, 90)
  if (!Array.isArray(result.tags) || result.tags.length > 128) fail('标签最多 128 个')
  result.tags = result.tags.map(tag => text(tag, '标签', 100, true))
  if (new Set(result.tags).size !== result.tags.length) fail('标签不能重复')
  object(result.equipment, '装备')
  const equipment = {}
  for (const [slot, item] of Object.entries(result.equipment)) {
    if (!EQUIPMENT_SLOTS.some(value => value.key === slot)) fail(`未知装备槽：${slot}`)
    if (item === null) continue
    object(item, '装备')
    equipment[slot] = { id: resourceId(item.id, '物品 ID'), count: number(item.count ?? 1, '物品数量', 1, 255, true), damage: number(item.damage ?? 0, '物品损伤值', 0, 32767, true), data: copy(object(item.data ?? {}, '物品数据')) }
  }
  result.equipment = equipment
  result.nbt = copy(object(result.nbt, 'NBT'))
  const others = entities.filter(entity => entity.id !== result.id)
  if (others.length + 1 > SCENE_LIMITS.groups) fail(`实体组最多 ${SCENE_LIMITS.groups} 个`)
  if (others.reduce((total, entity) => total + Number(entity.count ?? 1), result.count) > SCENE_LIMITS.instances) fail(`实体和玩家展开总数不能超过 ${SCENE_LIMITS.instances}`)
  const ownBytes = metadataBytes(result)
  if (ownBytes > SCENE_LIMITS.groupMetadata) fail('单个实体组的装备与 NBT 不能超过 256 KiB')
  if (others.reduce((total, entity) => total + metadataBytes(entity) * Number(entity.count ?? 1), ownBytes * result.count) > SCENE_LIMITS.metadata) fail('展开后的实体元数据不能超过 32 MiB')
  return result
}
export function countRemovedEntityEntries(scoreboards, actorId, count) {
  return (scoreboards ?? []).reduce((total, objective) => total + (objective.entries ?? []).filter(entry => entry.holder_type === 'entity' && entry.actor_id === actorId && entry.instance >= count).length, 0)
}
export function entityInstanceLabel(entity, instance = 0) {
  if (!entity) return '已删除的实体'
  return `${entity.name || entity.entity_type || (entity.kind === 'player' ? '玩家' : '实体')} #${Number(instance) + 1}`
}
export function recordIdentity(entry) {
  return entry.holder_type === 'entity' ? `entity:${entry.actor_id}:${entry.instance}` : `fake:${entry.holder}`
}
export function validateScoreEntry(source, entities) {
  const entry = { holder_type: source.holder_type, actor_id: '', instance: 0, holder: '', value: number(source.value, '分数', -2147483648, 2147483647, true) }
  if (entry.holder_type === 'entity') {
    const actor = entities.find(entity => entity.id === source.actor_id)
    if (!actor) fail('请选择已有的实体或玩家')
    entry.actor_id = actor.id
    entry.instance = number(source.instance, '实体实例序号', 0, Number(actor.count ?? 1) - 1, true)
  } else if (entry.holder_type === 'fake_player') {
    entry.holder = text(source.holder ?? '', '虚拟玩家名称', 100, true)
    if (entry.holder.startsWith('@') || entry.holder === '*') fail('虚拟玩家名称不能是选择器或 *')
  } else fail('计分记录类型无效')
  return entry
}
export function validateScoreboards(source, entities = []) {
  if (!Array.isArray(source) || source.length > SCENE_LIMITS.objectives) fail(`计分项最多 ${SCENE_LIMITS.objectives} 个`)
  if (source.reduce((total, objective) => total + (Array.isArray(objective.entries) ? objective.entries.length : 0), 0) > SCENE_LIMITS.records) fail(`计分记录总数不能超过 ${SCENE_LIMITS.records}`)
  const names = new Set()
  return source.map(objective => {
    const name = text(objective.name, '计分项名称', 64, true)
    if (/\s/.test(name)) fail('计分项名称不能包含空白字符')
    if (names.has(name)) fail(`计分项名称重复：${name}`)
    names.add(name)
    const display_name = text(objective.display_name ?? '', '显示名称', 100)
    if (!Array.isArray(objective.entries)) fail(`计分项 ${name} 的记录需要是数组`)
    const identities = new Set()
    const entries = objective.entries.map(source => {
      const entry = validateScoreEntry(source, entities)
      const identity = recordIdentity(entry)
      if (identities.has(identity)) fail(`计分项 ${name} 包含重复持有者`)
      identities.add(identity)
      return entry
    })
    return { name, display_name, entries }
  })
}
