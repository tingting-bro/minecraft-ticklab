<script setup>
import { computed, ref } from 'vue'
import Icon from './Icon.vue'
import { fmt } from '../lib'
const props = defineProps({ result: Object })
const emit = defineEmits(['select', 'export'])
const query = ref('')
const statuses = { success: '成功', failed: '失败', skipped: '跳过', submitted: '已提交，结果未回显', unsupported: '结果未确认', exited: '核心退出', timeout: '超时' }
const logs = computed(() => (props.result.logs || []).filter(item => `${item.command} ${item.output}`.toLowerCase().includes(query.value.trim().toLowerCase())))
</script>
<template>
  <section class="native-result-panel" aria-label="真实核心执行结果">
    <div class="native-result-heading"><span>原版核心 · {{ result.native?.version || result.source?.version || '1.21.130' }}</span><button class="btn secondary" @click="emit('export')"><Icon name="download" :size="14" />导出报告</button></div>
    <p class="native-explanation">指令由核心解析和执行。往返时间包含控制台同步；此结果用于核对指令行为。</p>
    <div class="native-summary"><span>派发 <b>{{ result.summary.executions }}</b> 次</span><span>成功 <b>{{ result.summary.successful }}</b> 次</span><span>失败 <b>{{ result.summary.failed }}</b> 次</span><span v-if="result.summary.submitted">未回显 <b>{{ result.summary.submitted }}</b> 次</span></div>
    <details v-if="result.warnings?.length || result.assumptions?.length" class="native-notes" :open="!result.complete"><summary>执行说明</summary><p v-for="(line, index) in [...(result.warnings || []), ...(result.assumptions || [])]" :key="index">{{ line }}</p></details>
    <label class="native-search"><Icon name="search" :size="15" /><input v-model="query" placeholder="搜索指令和原始输出" aria-label="搜索核心执行日志" /></label>
    <div class="table-scroll native-result-table"><table><thead><tr><th>Tick</th><th>状态</th><th>指令</th><th>往返 / ms</th><th>核心输出</th></tr></thead><tbody><tr v-for="(item, index) in logs" :key="index" @click="emit('select', item.block_id)"><td>{{ item.tick }}</td><td>{{ statuses[item.status] || item.status }}</td><td class="mono">{{ item.command }}</td><td>{{ fmt(item.elapsed_ms ?? item.roundtrip_ms ?? item.cost_ms, 2) }}</td><td><pre>{{ item.output }}</pre></td></tr></tbody></table><div v-if="!logs.length" class="panel-empty">无匹配记录</div></div>
  </section>
</template>
<style scoped>
.native-result-panel{display:flex;flex-direction:column;min-height:0;height:100%;padding:20px 24px}.native-result-heading{display:flex;align-items:center;justify-content:space-between;gap:15px;font-size:14px;color:#365846}.native-explanation,.native-notes{font-size:12px;line-height:1.8;color:#7c8b81}.native-summary{display:flex;gap:25px;margin:12px 0;font-size:12px;color:#657a6d}.native-summary b{color:#365846}.native-notes{max-height:150px;overflow:auto}.native-notes p{margin:5px 0}.native-search{display:flex;align-items:center;gap:10px;margin:12px 0}.native-search input{max-width:500px}.native-result-table{flex:1;min-height:150px;overflow:auto}.native-result-table table{width:100%}.native-result-table td{font-size:12px;vertical-align:top}.native-result-table pre{font:11px/1.7 Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere;min-width:200px;max-width:500px;margin:0}
</style>
