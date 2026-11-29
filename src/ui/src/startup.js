import { request } from './lib.js'
import { preloadCompletion } from './completionClient.js'

export async function loadWorkspace(onProgress, { signal, retry = false } = {}) {
  const check = () => { if (signal?.aborted) throw new DOMException('启动已取消', 'AbortError') }
  check()
  const healthPromise = request('/health')
  const projectsPromise = request('/project-summaries')
  // All promises get rejection handlers immediately, including during polling.
  const workspace = Promise.all([healthPromise, projectsPromise])
  workspace.catch(() => {})
  const deadline = performance.now() + 45000
  let first = true
  while (true) {
    check()
    const status = await request('/preload' + (first && retry ? '?retry=true' : ''))
    first = false
    if (status.error) throw new Error(status.error)
    onProgress({ progress: 8 + status.progress * .55, stage: 0, label: status.phase })
    if (status.ready) break
    if (performance.now() > deadline) throw new Error('本地引擎预加载超时，请重试')
    await new Promise(resolve => setTimeout(resolve, 120))
  }
  check()
  onProgress({ progress: 66, stage: 1, label: '连接指令与世界' })
  const [catalog, [health, projects]] = await Promise.all([request('/commands?compact=true'), workspace])
  check()
  onProgress({ progress: 81, stage: 1, label: '准备流畅的编辑体验' })
  await preloadCompletion(catalog)
  check()
  onProgress({ progress: 94, stage: 2, label: '打开你的工作台' })
  return { catalog, health, projects }
}
