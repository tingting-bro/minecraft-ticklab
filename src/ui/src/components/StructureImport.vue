<script setup>
import { computed, onMounted, ref } from 'vue'
import Icon from './Icon.vue'

const props = defineProps({ state: Object })
const emit = defineEmits(['close', 'retry'])
const entered = ref(false)
const stages = ['读取结构', '提取命令方块', '恢复三维连接', '展开到画布']
const flat = computed(() => props.state.stage >= 2)
const nodes = [
  { x: 76, y: 130, fx: 48, fy: 82 }, { x: 116, y: 150, fx: 98, fy: 82 },
  { x: 156, y: 170, fx: 148, fy: 82 }, { x: 196, y: 150, fx: 198, fy: 82 },
  { x: 236, y: 130, fx: 248, fy: 82 }, { x: 236, y: 82, fx: 298, fy: 82 },
  { x: 196, y: 62, fx: 298, fy: 148 }, { x: 156, y: 82, fx: 248, fy: 148 },
  { x: 116, y: 62, fx: 198, fy: 148 }, { x: 116, y: 110, fx: 148, fy: 148 },
]
onMounted(() => requestAnimationFrame(() => { entered.value = true }))
</script>

<template>
  <div class="modal-overlay structure-import-overlay" :class="{ entered }">
    <section class="structure-import-card" :class="{ complete: state.done, failed: state.error }" role="dialog" aria-modal="true" aria-label="导入原版结构" :aria-busy="!state.done && !state.error">
      <header><span class="structure-format"><Icon name="cube" :size="14" />MCSTRUCTURE</span><span class="structure-file" :title="state.filename">{{ state.filename }}</span></header>
      <div class="structure-visual" aria-hidden="true">
        <div class="structure-glow"></div>
        <svg viewBox="0 0 360 220">
          <defs><pattern id="structure-grid" width="25" height="25" patternUnits="userSpaceOnUse"><path d="M25 0H0V25" fill="none" stroke="#dce9e3" stroke-width=".6" /></pattern></defs>
          <rect x="12" y="32" width="336" height="166" fill="url(#structure-grid)" class="structure-grid" />
          <path class="structure-route spatial" :class="{ hidden: flat }" d="M76 130L116 150L156 170L196 150L236 130V82L196 62L156 82L116 62V110" />
          <path class="structure-route planar" :class="{ visible: flat }" d="M48 82H298V148H148" />
          <g v-for="(node, index) in nodes" :key="index" class="structure-node" :class="{ root: !index }" :style="{ transform: `translate(${flat ? node.fx : node.x}px, ${flat ? node.fy : node.y}px)`, '--delay': `${index * 45}ms` }">
            <g class="structure-cube"><path class="cube-top" d="M0-13 13-6 0 1-13-6Z"/><path class="cube-left" d="M-13-6 0 1V15l-13-7Z"/><path class="cube-right" d="M0 1 13-6V8L0 15Z"/><path class="cube-arrow" d="m3 4 6-3m-3-1 3 1-1 4"/></g>
          </g>
          <g v-if="state.done" class="structure-success"><circle cx="308" cy="184" r="15"/><path d="m301 184 5 5 9-10"/></g>
        </svg>
        <span class="structure-dimension">{{ flat ? '二维展开 · 连接已保留' : '三维结构 · 识别连接' }}</span>
      </div>
      <div class="structure-import-copy" role="status" aria-live="polite">
        <h2>{{ state.error ? '结构未能导入' : state.done ? '命令链已就位' : stages[state.stage] }}</h2>
        <p>{{ state.error || (state.done ? `已导入 ${state.summary.blocks} 个命令方块，保留 ${state.summary.connections} 条连接` : '保留指令、执行参数和三维连锁顺序') }}</p>
      </div>
      <template v-if="!state.error">
        <div class="structure-progress" role="progressbar" aria-label="结构导入进度" :aria-valuenow="state.progress" aria-valuemin="0" aria-valuemax="100"><i :style="{ transform: `scaleX(${state.progress / 100})` }"></i></div>
        <div class="structure-stages"><span v-for="(label, index) in stages" :key="label" :class="{ active: index === state.stage && !state.done, finished: index < state.stage || state.done }"><i>{{ index < state.stage || state.done ? '✓' : `0${index + 1}` }}</i>{{ label }}</span></div>
      </template>
      <footer v-else><button class="btn secondary" @click="emit('close')">关闭</button><button class="btn primary" @click="emit('retry')"><Icon name="upload" :size="14" />重新选择文件</button></footer>
      <small class="structure-import-note">仅导入命令方块 · 保留原始坐标执行上下文</small>
    </section>
  </div>
</template>

<style scoped>
.structure-import-overlay{z-index:150;background:rgba(242,247,244,.86);backdrop-filter:blur(5px);opacity:0;transition:opacity .3s ease}.structure-import-overlay.entered{opacity:1}.structure-import-card{width:min(520px,calc(100vw - 48px));padding:25px 30px 24px;border:1px solid #e0eae4;border-radius:14px;background:linear-gradient(155deg,#fff,#f8fbf9);box-shadow:0 20px 80px #234f3820;transform:translateY(12px) scale(.98);transition:transform .5s cubic-bezier(.2,.8,.2,1);overflow:hidden}.entered .structure-import-card{transform:translateY(0) scale(1)}header{display:flex;align-items:center;gap:15px}.structure-format{display:flex;align-items:center;gap:7px;color:#4b7d69;font:10px/1.4 Consolas,monospace;letter-spacing:1.2px}.structure-file{margin-left:auto;max-width:230px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#8c9f95;font-size:11px}.structure-visual{position:relative;height:222px;margin:5px -5px 12px}.structure-visual svg{position:relative;width:100%;height:100%;overflow:visible}.structure-glow{position:absolute;inset:28px 35px 15px;border-radius:50%;background:radial-gradient(ellipse,#d8eee3a0,transparent 70%);animation:structure-breathe 2.8s ease-in-out infinite}.structure-grid{opacity:.65}.structure-route{fill:none;stroke:#6eaa90;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:5 6;animation:structure-flow 1.2s linear infinite;transition:opacity .7s ease}.structure-route.spatial.hidden{opacity:0}.structure-route.planar{opacity:0}.structure-route.planar.visible{opacity:.7}.structure-node{transition:transform 1s cubic-bezier(.25,.8,.25,1);transition-delay:var(--delay)}.structure-cube{animation:structure-float 2.8s ease-in-out infinite;animation-delay:var(--delay);stroke:#49866b;stroke-width:.7}.cube-top{fill:#d9eee2}.cube-left{fill:#8bb79f}.cube-right{fill:#b8dbc7}.cube-arrow{fill:none;stroke:#fff;stroke-width:1.4;stroke-linejoin:round}.root .cube-top{fill:#f6dfba}.root .cube-left{fill:#ca995d}.root .cube-right{fill:#e6bd85}.root .structure-cube{stroke:#a67c46}.structure-dimension{position:absolute;bottom:-3px;left:0;right:0;text-align:center;color:#88a092;font-size:10px;letter-spacing:1px}.structure-import-copy{text-align:center;min-height:73px}.structure-import-copy h2{font-size:20px;font-weight:500;letter-spacing:.8px;margin:12px 0 10px;color:#315a47}.structure-import-copy p{font-size:12px;line-height:1.8;color:#8a9c92;margin:0}.structure-progress{height:3px;background:#e6eee9;border-radius:4px;overflow:hidden;margin:22px 0 18px}.structure-progress i{display:block;width:100%;height:100%;background:#429978;border-radius:4px;transform-origin:left;transition:transform .65s cubic-bezier(.2,.7,.2,1)}.structure-stages{display:flex;justify-content:space-between;gap:8px}.structure-stages span{font-size:10px;color:#a7b6ad;display:flex;flex-direction:column;align-items:center;gap:8px;transition:color .4s}.structure-stages i{font:10px Consolas,monospace;display:grid;place-items:center;width:22px;height:22px;border:1px solid #e0e9e3;border-radius:50%;transition:all .4s}.structure-stages .active{color:#368461}.structure-stages .active i{border-color:#8ab9a2;box-shadow:0 0 0 4px #e6f2eb}.structure-stages .finished{color:#62947b}.structure-stages .finished i{background:#e7f2eb;border-color:#d8e9df}.structure-import-note{display:block;text-align:center;font-size:10px;color:#a5b3aa;margin-top:24px}.structure-success{animation:structure-appear .45s ease both}.structure-success circle{fill:#36956f;stroke:#fff;stroke-width:3}.structure-success path{fill:none;stroke:white;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}.complete .structure-cube{animation-play-state:paused}.failed .structure-import-copy h2{color:#9f634a}footer{display:flex;justify-content:center;gap:10px;margin-top:20px}@keyframes structure-flow{to{stroke-dashoffset:-22}}@keyframes structure-breathe{50%{opacity:.55;transform:scale(.93)}}@keyframes structure-float{50%{transform:translateY(-3px)}}@keyframes structure-appear{from{opacity:0;transform:translateY(5px)}to{opacity:1;transform:translateY(0)}}@media(prefers-reduced-motion:reduce){.structure-cube,.structure-glow,.structure-route{animation:none}.structure-node{transition-duration:.15s;transition-delay:0ms}}
</style>
