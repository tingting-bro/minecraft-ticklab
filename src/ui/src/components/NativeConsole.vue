<script setup>
import { onMounted, ref } from 'vue'
import CommandEditor from './CommandEditor.vue'
import Icon from './Icon.vue'
import { download, request } from '../lib'

const props = defineProps({ project: Object, catalog: Object, selectedCommand: { type: String, default: '' } })
const emit = defineEmits(['close'])
const text = ref(props.selectedCommand), busy = ref(false), status = ref(null), notice = ref(''), results = ref([])
const outputText = value => Array.isArray(value) ? value.join('\n') : String(value ?? '')
const statusText = value => ({ success: '核心执行成功', failed: '核心执行失败', submitted: '已提交，结果未确认', timeout: '等待核心超时', exited: '核心已退出' }[value] || value)
async function inspect() {
  try { status.value = await request('/native/status', { timeoutMs: 2000 }) } catch (error) { if (!busy.value) notice.value = error.message }
}
async function execute() {
  const commands = text.value.split(/\r?\n/).filter(line => line.trim() && !/^\s*#/.test(line))
  if (!commands.length) { notice.value = '请输入指令'; return }
  busy.value = true; notice.value = ''
  const progress = setInterval(inspect, 1000)
  try {
    const value = await request('/native/execute', { method: 'POST', timeoutMs: 185000, body: JSON.stringify({ commands }) })
    results.value.push(...value.commands)
    results.value = results.value.slice(-3000)
    await inspect()
  } catch (error) { notice.value = error.message }
  finally { clearInterval(progress); busy.value = false }
}
async function stop() {
  busy.value = true; notice.value = ''
  try { status.value = await request('/native/stop', { method: 'POST' }) }
  catch (error) { notice.value = error.message }
  finally { busy.value = false }
}
function loadProject() { text.value = props.project.blocks.map(block => block.command).filter(Boolean).join('\n') }
async function exportResults() {
  try { await download(`${props.project.name}.native.json`, { source: props.catalog?.source, status: status.value, commands: results.value }) }
  catch (error) { notice.value = error.message }
}
onMounted(inspect)
</script>

<template>
  <div class="modal-overlay" @mousedown.self="!busy && emit('close')">
    <section class="modal native-console" role="dialog" aria-modal="true" aria-label="原版核心执行" @keydown.esc.stop="!busy && emit('close')">
      <header class="modal-header"><h2>原版核心执行</h2><button class="icon-btn close-modal" :disabled="busy" aria-label="关闭核心控制台" @click="emit('close')"><Icon name="close" /></button></header>
      <div class="dialog-body">
        <p class="native-description">指令直接交给指定核心解析和执行，包含四级权限指令。使用独立核心会话世界，状态保留至停止；每行依次执行一条指令。</p>
        <div class="native-status"><span>{{ busy ? status?.stage_message || '正在准备原版核心，首次启动通常需要 30–60 秒' : status?.ready ? '核心运行中' : '等待启动' }}</span><span v-if="status?.version">{{ status.version }}</span><button class="btn secondary" :disabled="busy" @click="loadProject">载入工程指令</button></div>
        <CommandEditor v-model="text" :catalog="catalog" :blocks="project.blocks" :entities="project.entities" :scoreboards="project.scoreboards" :multiline="true" :disabled="busy" />
        <p class="native-description">工程指令可直接载入；玩家、实体、计分与方块状态以此核心会话为准。首次执行需要等待核心启动。</p>
        <div v-if="notice" class="inline-notice warning">{{ notice }}</div>
        <div class="native-output" aria-live="polite">
          <article v-for="(item, index) in results" :key="index">
            <div class="native-command">{{ item.command }}</div>
            <pre v-if="outputText(item.stdout)">{{ outputText(item.stdout) }}</pre>
            <pre v-if="outputText(item.stderr)" class="native-stderr">{{ outputText(item.stderr) }}</pre>
            <div v-for="(message, messageIndex) in item.resolved_messages || []" :key="messageIndex" class="native-resolved"><small>核心解析消息 · 广播前<template v-if="message.truncated"> · 超出采集上限，原文 {{ message.original_length_bytes }} 字节</template></small><pre>{{ message.text }}</pre></div>
            <small>{{ statusText(item.status) || item.output_kind || (item.submitted ? '已提交，未观察到返回文本' : '未提交') }}<template v-if="item.success_count != null"> · 成功次数 {{ item.success_count }}</template></small>
          </article>
          <p v-if="!results.length" class="native-description">执行结果将保留核心原始文本。没有返回文本的指令会显示提交状态。</p>
        </div>
      </div>
      <footer class="modal-footer"><button class="btn secondary" :disabled="busy" @click="stop">停止核心</button><button class="btn secondary" :disabled="!results.length || busy" @click="exportResults">导出记录</button><button class="btn primary" :disabled="busy" @click="execute"><Icon :name="busy ? 'clock' : 'play'" :size="14" />{{ busy ? '核心执行中' : '执行全部指令' }}</button></footer>
    </section>
  </div>
</template>

<style scoped>
.native-console{width:min(1000px,94vw);max-height:92vh;display:flex;flex-direction:column}.native-console .dialog-body{overflow:auto;min-height:0}.native-description{font-size:12px;line-height:1.8;color:#718177;margin:0 0 12px}.native-status{display:flex;align-items:center;gap:12px;font-size:12px;color:#476052;margin-bottom:12px}.native-status button{margin-left:auto}.native-output{max-height:36vh;overflow:auto;margin-top:16px;border:1px solid #e0e8e3;border-radius:5px;padding:12px}.native-output article+article{border-top:1px solid #e5ece7;margin-top:10px;padding-top:10px}.native-command{font:12px Consolas,monospace;color:#25674e;white-space:pre-wrap}.native-output pre{font:12px/1.6 Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere;margin:6px 0}.native-output small{font-size:10px;color:#88988d}.native-output .native-stderr{color:#9c6547}
</style>
