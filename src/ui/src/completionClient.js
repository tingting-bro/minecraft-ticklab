let worker, serial = 0, epoch = 0, initializedCatalog, initialization
const pending = new Map()

function stop(error) {
  worker?.terminate(); worker = null; initializedCatalog = null; initialization = null
  for (const task of pending.values()) { clearTimeout(task.timer); task.reject(error) }
  pending.clear()
}

function send(type, payload) {
  if (!worker) {
    worker = new Worker(new URL('./completion.worker.js', import.meta.url), { type: 'module', name: 'ticklab-completion' })
    epoch++
    worker.onmessage = ({ data }) => {
      const task = pending.get(data.id)
      if (!task) return
      pending.delete(data.id); clearTimeout(task.timer)
      data.error ? task.reject(new Error(data.error)) : task.resolve(data.result)
    }
    worker.onerror = () => stop(new Error('补全后台加载失败'))
  }
  return new Promise((resolve, reject) => {
    const id = ++serial
    const timer = setTimeout(() => stop(new Error('补全后台响应超时')), 15000)
    pending.set(id, { resolve, reject, timer })
    try { worker.postMessage({ id, type, payload }) }
    catch (error) { pending.delete(id); clearTimeout(timer); reject(error) }
  })
}

export function preloadCompletion(catalog) {
  if (catalog === initializedCatalog && initialization) return initialization
  initializedCatalog = catalog
  initialization = send('init', { catalog }).then(result => ({ ...result, epoch })).catch(error => { initializedCatalog = null; initialization = null; throw error })
  return initialization
}

export const updateCompletionScene = payload => send('scene', payload)
export const requestCompletion = payload => send('complete', payload)
export function releaseCompletionScene(client) { if (worker) send('release', { client }).catch(() => {}) }

export function completionSceneSnapshot(client, { blocks, entities, scoreboards, resources }) {
  return { client,
    blocks: blocks.map(item => ({ command: item.command })),
    entities: entities.map(item => ({ name: item.name, kind: item.kind, entity_type: item.entity_type, tags: [...(item.tags ?? [])] })),
    scoreboards: scoreboards.map(item => ({ name: item.name, entries: (item.entries ?? []).filter(entry => entry.holder_type === 'fake_player').map(entry => ({ holder_type: 'fake_player', holder: entry.holder })) })),
    resources: Object.fromEntries(Object.entries(resources).map(([key, value]) => [key, Object.fromEntries(Object.keys(value ?? {}).map(name => [name, true]))])) }
}
