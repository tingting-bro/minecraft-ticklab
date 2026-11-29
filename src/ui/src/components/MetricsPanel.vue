<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import Icon from './Icon.vue'
import { fmt, types } from '../lib'
import { filterCosts, filterLogs, timelineGeometry, timelineIndexAtX } from '../resultView.js'
const props = defineProps({ result: Object, blocks: Array, catalog: Object })
const emit = defineEmits(['select', 'export'])
const tab = ref('overview'), chartElement = ref(null), chartWidth = ref(900)
const logFilters = reactive({ query: '', status: '', type: '', from: '', to: '' })
const costFilters = reactive({ query: '', type: '', minimum: '', maximum: '', sort: 'total_ms' })
const showLogFilters = ref(false), showCostFilters = ref(false)
const statuses = { success: '成功', failed: '失败', skipped: '跳过', unsupported: '未支持' }
const blockMap = computed(() => new Map(props.blocks.map(item => [item.id, item])))
const logs = computed(() => filterLogs(props.result?.logs || [], logFilters, blockMap.value))
const costs = computed(() => filterCosts(props.result?.blocks || [], costFilters, blockMap.value))
const chart = computed(() => timelineGeometry(props.result?.timeline || [], chartWidth.value))
const activeTick = ref(null)
const chartDetail = computed(() => {
  const item = props.result?.timeline?.[activeTick.value]
  const point = chart.value.points[activeTick.value]
  if (activeTick.value === null || !item || !point) return null
  return { item, x: point[0], y: point[1], tooltipX: Math.max(chart.value.left, Math.min(chart.value.right - 198, point[0] + 12)) }
})
watch([() => props.result, tab], () => { activeTick.value = null })
function inspectTick(event) {
  const matrix = event.currentTarget.getScreenCTM()
  if (!matrix) return
  const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse())
  activeTick.value = point.y < chart.value.top || point.y > chart.value.bottom ? null : timelineIndexAtX(chart.value, point.x)
}
function navigateTick(event) {
  const last = (props.result?.timeline?.length || 0) - 1
  if (last < 0 || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  activeTick.value = event.key === 'Home' ? 0 : event.key === 'End' ? last : Math.max(0, Math.min(last, (activeTick.value ?? 0) + (event.key === 'ArrowRight' ? 1 : -1)))
}
const metrics = computed(() => props.result ? [
  { label: '平均 MSPT', value: fmt(props.result.summary.avg_mspt), unit: 'ms / tick', path: 'M3 12h4l2-6 4 12 2-6h6' },
  { label: '峰值 MSPT', value: fmt(props.result.summary.peak_mspt), unit: 'ms / tick', path: 'M3 18h18M5 15l7-11 7 11M12 4v10' },
  { label: '预计 TPS', value: fmt(props.result.summary.estimated_tps, 2), unit: '/ 20', path: 'M4 17a8 8 0 1 1 16 0M12 13l5-5M7 17h10' },
  { label: '执行次数', value: props.result.summary.executions.toLocaleString('zh-CN'), unit: '次', path: 'M7 4v16M17 4v16M3 9h18M3 15h18' },
] : [])
let observer
onMounted(() => {
  observer = new ResizeObserver(entries => { chartWidth.value = Math.max(320, Math.round(entries[0].contentRect.width)) })
  if (chartElement.value) observer.observe(chartElement.value)
})
onBeforeUnmount(() => observer?.disconnect())
function resetLogs() { Object.assign(logFilters, { query: '', status: '', type: '', from: '', to: '' }) }
function resetCosts() { Object.assign(costFilters, { query: '', type: '', minimum: '', maximum: '', sort: 'total_ms' }) }
</script>

<template>
  <section class="metrics-panel result-panel" aria-label="仿真分析结果">
    <div class="panel-tabs"><div class="tabs">
      <button :class="{ active: tab === 'overview' }" @click="tab = 'overview'">性能概览</button>
      <button :class="{ active: tab === 'logs' }" @click="tab = 'logs'">执行日志</button>
      <button :class="{ active: tab === 'costs' }" @click="tab = 'costs'">方块耗时</button>
      <button :class="{ active: tab === 'model' }" @click="tab = 'model'">模型范围</button>
    </div><div class="panel-actions"><span v-if="result" class="subtle">{{ result.summary.ticks }} Tick</span><button class="icon-btn" aria-label="导出报告" title="导出报告（JSON ≤10 MiB）" :disabled="!result" @click="emit('export')"><Icon name="download" :size="16" /></button></div></div>
    <button v-if="result?.complete === false" class="incomplete-result" @click="tab = 'model'"><Icon name="info" :size="14" /><span>结果不完整，耗时可能低估</span><span>查看 {{ result.warnings.length }} 项提示</span></button>

    <div v-show="tab === 'overview'" class="result-overview">
      <div class="result-metrics"><div v-for="metric in metrics" :key="metric.label" class="result-metric">
        <div class="result-metric-label"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="metric.path" /></svg><span>{{ metric.label }}</span></div>
        <div class="result-metric-value">{{ metric.value }}<small>{{ metric.unit }}</small></div>
      </div></div>
      <div ref="chartElement" class="result-chart">
        <div class="result-chart-heading"><span>{{ result?.limits?.timeline_stride > 1 ? `MSPT / ${result.limits.timeline_stride} Tick 区间均值` : 'MSPT / Tick' }}</span><span v-if="result">失败 {{ result.summary.failed }} 次</span></div>
        <svg :viewBox="`0 0 ${chartWidth} 254`" width="100%" height="254" preserveAspectRatio="xMidYMid meet" role="slider" tabindex="0" aria-label="每 Tick MSPT 时间线，鼠标悬停或使用左右方向键查看每刻耗时" :aria-valuemin="result?.timeline[0]?.tick ?? 0" :aria-valuemax="result?.timeline.at(-1)?.tick ?? 0" :aria-valuenow="chartDetail?.item.tick ?? result?.timeline[0]?.tick ?? 0" :aria-valuetext="chartDetail ? `Tick ${chartDetail.item.tick}，MSPT ${fmt(chartDetail.item.mspt, 6)} 毫秒` : '使用左右方向键查看每刻耗时'" @pointermove="inspectTick" @pointerleave="activeTick = null" @focus="activeTick = activeTick ?? (chart.points.length ? 0 : null)" @blur="activeTick = null" @keydown="navigateTick">
          <g v-for="ratio in [0, .5, 1]" :key="ratio"><line :x1="chart.left" :x2="chart.right" :y1="chart.bottom - ratio * (chart.bottom - chart.top)" :y2="chart.bottom - ratio * (chart.bottom - chart.top)" stroke="#e5e9e7" stroke-dasharray="3 4" /><text :x="chart.left - 12" :y="chart.bottom - ratio * (chart.bottom - chart.top) + 4" text-anchor="end">{{ fmt(chart.scale * ratio, 2) }}</text></g>
          <path :d="chart.area" fill="#208a78" fill-opacity=".035" /><path :d="chart.line" fill="none" stroke="#208a78" stroke-width="1.5" vector-effect="non-scaling-stroke" />
          <circle v-if="chart.points.length === 1" :cx="chart.points[0][0]" :cy="chart.points[0][1]" r="3" fill="#208a78" />
          <text :x="chart.left" y="246">Tick {{ result?.timeline[0]?.tick ?? 0 }}</text><text :x="chart.right" y="246" text-anchor="end">Tick {{ result?.timeline.at(-1)?.end_tick ?? result?.timeline.at(-1)?.tick ?? 0 }}</text>
          <g v-if="chartDetail" class="chart-inspection" pointer-events="none">
            <line :x1="chartDetail.x" :x2="chartDetail.x" :y1="chart.top" :y2="chart.bottom" stroke="#208a78" stroke-opacity=".5" stroke-dasharray="4 3" />
            <circle :cx="chartDetail.x" :cy="chartDetail.y" r="4" fill="#208a78" stroke="white" stroke-width="2" />
            <g :transform="`translate(${chartDetail.tooltipX}, ${chart.top + 6})`" class="chart-tooltip" role="tooltip">
              <rect width="198" :height="chartDetail.item.tick_count > 1 ? 86 : 64" rx="6" fill="white" stroke="#cdded6" />
              <text x="12" y="23" class="chart-tooltip-tick">Tick {{ chartDetail.item.tick }}{{ chartDetail.item.tick_count > 1 ? `–${chartDetail.item.end_tick}` : '' }}</text>
              <text x="12" y="46" class="chart-tooltip-value">MSPT {{ fmt(chartDetail.item.mspt, 6) }} ms</text>
              <text v-if="chartDetail.item.tick_count > 1" x="12" y="69" class="chart-tooltip-value">峰值 {{ fmt(chartDetail.item.peak_mspt, 6) }} ms</text>
            </g>
          </g>
        </svg>
        <p class="chart-help">{{ result?.limits?.timeline_stride > 1 ? '长时间线按区间显示均值，悬停查看区间峰值；汇总覆盖全部 Tick。' : '悬停查看每刻耗时 · MSPT 为单刻处理耗时；20 TPS 对应每刻 50 ms 的时间预算。' }}</p>
      </div>
    </div>

    <div v-if="tab === 'logs'" class="result-table-pane">
      <div class="result-filter-bar"><label class="result-search"><Icon name="search" :size="15" /><input v-model="logFilters.query" aria-label="搜索日志" /></label><button class="btn secondary" :aria-expanded="showLogFilters" @click="showLogFilters = !showLogFilters">筛选日志</button><span class="subtle">{{ logs.length }} 条</span></div>
      <div v-if="showLogFilters" class="result-filter-fields"><label>执行状态<select v-model="logFilters.status"><option value="">全部状态</option><option v-for="(name, value) in statuses" :key="value" :value="value">{{ name }}</option></select></label><label>方块类型<select v-model="logFilters.type"><option value="">全部类型</option><option v-for="(info, value) in types" :key="value" :value="value">{{ info.short }}</option></select></label><label>起始 Tick<input v-model="logFilters.from" type="number" min="0" step="1" /></label><label>结束 Tick<input v-model="logFilters.to" type="number" min="0" step="1" /></label><button class="btn secondary" @click="resetLogs">重置筛选</button></div>
      <div class="table-scroll result-table-scroll"><table><thead><tr><th>Tick</th><th>状态</th><th>指令</th><th>耗时 / ms</th><th>输出</th></tr></thead><tbody><tr v-for="(item, index) in logs" :key="index" @click="emit('select', item.block_id)"><td class="mono">{{ item.tick }}</td><td><span class="log-status" :class="item.status">{{ statuses[item.status] }}</span></td><td class="mono command-cell">{{ item.command }}</td><td class="mono">{{ fmt(item.cost_ms) }}</td><td class="output-cell" :title="item.output">{{ item.output }}</td></tr></tbody></table><div v-if="!logs.length" class="panel-empty">无匹配记录</div></div>
    </div>

    <div v-if="tab === 'costs'" class="result-table-pane">
      <div class="result-filter-bar"><label class="result-search"><Icon name="search" :size="15" /><input v-model="costFilters.query" aria-label="搜索方块耗时" /></label><button class="btn secondary" :aria-expanded="showCostFilters" @click="showCostFilters = !showCostFilters">筛选耗时</button><span class="subtle">{{ costs.length }} 个方块</span></div>
      <div v-if="showCostFilters" class="result-filter-fields"><label>方块类型<select v-model="costFilters.type"><option value="">全部类型</option><option v-for="(info, value) in types" :key="value" :value="value">{{ info.short }}</option></select></label><label>最小总耗时 / ms<input v-model="costFilters.minimum" type="number" min="0" step="any" /></label><label>最大总耗时 / ms<input v-model="costFilters.maximum" type="number" min="0" step="any" /></label><label>降序排列<select v-model="costFilters.sort"><option value="total_ms">总耗时</option><option value="avg_ms">平均耗时</option><option value="executions">执行次数</option></select></label><button class="btn secondary" @click="resetCosts">重置筛选</button></div>
      <div class="table-scroll result-table-scroll"><table><thead><tr><th>命令方块</th><th>指令</th><th>执行次数</th><th>平均耗时 / ms</th><th>总耗时 / ms</th></tr></thead><tbody><tr v-for="item in costs" :key="item.block_id" @click="emit('select', item.block_id)"><td>{{ blockMap.get(item.block_id)?.label || types[blockMap.get(item.block_id)?.type]?.name }}</td><td class="mono command-cell">{{ blockMap.get(item.block_id)?.command }}</td><td>{{ item.executions }}</td><td class="mono">{{ fmt(item.avg_ms) }}</td><td class="mono">{{ fmt(item.total_ms) }}</td></tr></tbody></table><div v-if="!costs.length" class="panel-empty">无匹配方块</div></div>
    </div>

    <div v-if="tab === 'model'" class="model-content"><div><h4>模型估算，未经真实核心校准</h4><div v-if="result?.warnings.length" class="model-warnings"><p v-for="(warning, index) in result.warnings" :key="index">{{ warning }}</p></div><details><summary>模型假设与支持范围</summary><p v-for="(line, index) in [...(result?.assumptions || []), ...(catalog?.limitations || [])]" :key="index">{{ line }}</p></details></div><div v-if="result" class="execution-meta"><span>模型版本 <b>{{ result.model_version }}</b></span><span>Python 执行时间 <b>{{ fmt(result.summary.wall_time_ms, 2) }} ms</b></span><span>运行后实体总数 <b>{{ result.world.entities }}</b></span><span>运行后玩家数 <b>{{ result.world.players }}</b></span><span>实体计分记录 <b>{{ result.world.scoreboard_entity_entries }}</b></span><span>虚拟玩家计分记录 <b>{{ result.world.scoreboard_fake_entries }}</b></span></div></div>
  </section>
</template>

<style scoped>
.result-chart>svg{outline:none;outline-offset:4px}.result-chart>svg:focus-visible{outline:2px solid #208a78;border-radius:4px}.chart-tooltip{filter:drop-shadow(0 2px 5px #234e3220)}.result-chart .chart-tooltip-tick{fill:#526b5f;font-size:12px}.result-chart .chart-tooltip-value{fill:#236c59;font-size:12px;font-weight:600;font-variant-numeric:tabular-nums}.chart-help{margin:10px 0 0;color:#87958d;font-size:11px;line-height:1.7}
.result-panel{display:flex;flex-direction:column;min-height:0;height:100%}.result-overview{padding:24px 26px}.result-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:24px;padding-bottom:26px;border-bottom:1px solid #e7ece9}.result-metric-label{display:flex;gap:9px;align-items:center;color:#77867f;font-size:12px}.result-metric-label svg{color:#58756a}.result-metric-value{margin-top:15px;font-size:27px;line-height:1.15;font-weight:600;letter-spacing:-.5px;color:#33463e;font-variant-numeric:tabular-nums}.result-metric-value small{margin-left:8px;font-size:11px;font-weight:400;letter-spacing:0;color:#89958f}.result-chart{margin-top:24px}.result-chart-heading{display:flex;justify-content:space-between;font-size:12px;color:#7b8982;margin-bottom:10px}.result-chart>svg{display:block;max-height:none;height:254px}.result-chart text{font:11px 'Segoe UI','Microsoft YaHei',sans-serif;fill:#87958d;letter-spacing:0}.result-table-pane{display:flex;flex-direction:column;flex:1;min-height:0}.result-filter-bar{display:flex;align-items:center;gap:12px;padding:14px 24px;border-bottom:1px solid #e8edea}.result-search{display:flex;align-items:center;gap:8px;max-width:420px;flex:1;color:#82958b}.result-search input{height:32px;background:transparent;border:0;box-shadow:none;padding:0}.result-filter-bar .subtle{margin-left:auto}.result-filter-fields{display:flex;flex-wrap:wrap;gap:12px;align-items:flex-end;padding:14px 24px;border-bottom:1px solid #e8edea;background:#fafcfa}.result-filter-fields label{display:flex;flex-direction:column;gap:6px;flex:1;min-width:110px;font-size:11px;color:#718177}.result-filter-fields input,.result-filter-fields select{height:32px;font-size:12px}.result-table-scroll{flex:1;min-height:200px;max-height:none}.result-table-scroll table{width:100%}.result-table-scroll td{font-size:12px;height:43px}.result-table-scroll .command-cell{max-width:360px}.result-table-scroll .output-cell{max-width:360px}.result-panel .panel-tabs{flex-shrink:0}.result-panel .incomplete-result{flex-shrink:0}.result-panel .model-content{overflow:auto}.result-panel .execution-meta b{font-variant-numeric:tabular-nums}@media(max-width:1100px){.result-metrics{gap:14px}.result-metric-value{font-size:23px}.result-metric-value small{display:block;margin:7px 0 0}}
</style>
