export const defaults = () => ({ edition: 'bedrock', version: '1.21.130', cpu_name: '自定义处理器', cpu_ghz: 3.6, cpu_cores: 6, memory_gb: 8, cache_mb: 16, simulation_distance: 4, loaded_chunks: 64, baseline_mspt: 0, world_y: 64, seed: 42, calibration_factor: 1 })
export const types = {
  impulse: { name: '脉冲命令方块', short: '脉冲' },
  chain: { name: '连锁命令方块', short: '连锁' },
  repeat: { name: '循环命令方块', short: '循环' },
}
export const directions = ['east', 'south', 'west', 'north']
export const vectors = { east: [1, 0], south: [0, 1], west: [-1, 0], north: [0, -1] }
export const directionNames = { east: '东 →', south: '南 ↓', west: '西 ←', north: '北 ↑' }
export const uid = () => crypto.randomUUID()
export const block = (type, x, z) => ({ id: uid(), type, x, z, facing: 'east', command: '', conditional: false, always_active: true, powered: false, delay_ticks: 0, execute_first_tick: true, label: '' })
export const clone = value => JSON.parse(JSON.stringify(value))
export const fmt = (value, digits = 3) => Number(value ?? 0).toLocaleString('zh-CN', { maximumFractionDigits: digits, minimumFractionDigits: digits })
export async function request(path, options = {}) {
  const { timeoutMs = 30000, ...fetchOptions } = options
  const controller = new AbortController()
  const timer = timeoutMs > 0 ? setTimeout(() => controller.abort(), timeoutMs) : null
  try {
    const response = await fetch('/api' + path, { ...fetchOptions, signal: controller.signal, headers: { 'Content-Type': 'application/json', ...(fetchOptions.headers || {}) } })
    if (!response.ok) {
      let body
      try { body = await response.json() } catch { body = null }
      const detail = body?.detail
      const message = Array.isArray(detail) ? detail.map(item => `${item.loc?.slice(1).join('.') || '参数'}: ${item.msg}`).join('；') : typeof detail === 'string' ? detail : `请求失败 (${response.status})`
      throw new Error(message)
    }
    return response.status === 204 ? null : await response.json()
  } catch (error) {
    if (controller.signal.aborted) throw new Error(`请求等待超过 ${Math.round(timeoutMs / 1000)} 秒，请检查本地服务后重试`)
    throw error
  } finally { clearTimeout(timer) }
}
function desktopApi() {
  if (window.pywebview?.api?.export_json) return Promise.resolve(window.pywebview.api)
  return new Promise((resolve, reject) => {
    const ready = () => {
      if (!window.pywebview?.api?.export_json) return
      cleanup(); resolve(window.pywebview.api)
    }
    const timeout = setTimeout(() => { cleanup(); reject(new Error('桌面文件接口未就绪，请重试导出')) }, 8000)
    function cleanup() { clearTimeout(timeout); window.removeEventListener('pywebviewready', ready) }
    window.addEventListener('pywebviewready', ready)
    ready()
  })
}
export async function download(name, data) {
  const payload = JSON.stringify(data, null, 2)
  const api = await desktopApi()
  const response = await api.export_json(name, payload)
  if (response?.error) throw new Error(response.error)
  if (!response || (!response.saved && !response.cancelled)) throw new Error('文件未能导出，请重试')
  return response
}
