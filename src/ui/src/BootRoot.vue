<script setup>
import { markRaw, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue'
import BootScreen from './components/BootScreen.vue'
import { loadWorkspace } from './startup.js'

const view = shallowRef(null), bootstrap = shallowRef(null)
const state = reactive({ progress: 0, stage: 0, label: '准备你的创作空间', error: '' })
const revealed = ref(false), showSplash = ref(true)
let controller, generation = 0, exitTimer
const paint = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
async function start() {
  controller?.abort(); controller = new AbortController()
  const ticket = ++generation, started = performance.now()
  state.error = ''; state.progress = 0; state.stage = 0
  try {
    const [component, data] = await Promise.all([
      import('./App.vue'),
      loadWorkspace(value => { if (ticket === generation) Object.assign(state, value) }, { signal: controller.signal, retry: ticket > 1 }),
    ])
    if (ticket !== generation) return
    bootstrap.value = markRaw(data); view.value = markRaw(component.default)
    await nextTick(); await paint()
    if (document.fonts?.ready) await document.fonts.ready
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    // A short entrance lets the cubes assemble; no fabricated loading progress.
    await new Promise(resolve => setTimeout(resolve, Math.max(0, (reduced ? 0 : 1800) - (performance.now() - started))))
    if (ticket !== generation) return
    state.progress = 100; state.label = '一切就绪'; revealed.value = true
    exitTimer = setTimeout(() => { showSplash.value = false }, reduced ? 60 : 850)
  } catch (error) {
    if (ticket === generation && error.name !== 'AbortError') state.error = error.message || '工作台加载失败'
  }
}
onMounted(start)
onBeforeUnmount(() => { generation++; controller?.abort(); clearTimeout(exitTimer) })
</script>

<template>
  <div class="boot-root" :class="{ 'is-revealed': revealed, 'is-loading': showSplash }">
    <div class="workspace-reveal" :inert="!revealed || undefined" :aria-hidden="!revealed">
      <component :is="view" v-if="view" :bootstrap="bootstrap" />
    </div>
    <BootScreen v-if="showSplash" v-bind="state" :leaving="revealed" @retry="start" />
  </div>
</template>

<style>
.boot-root.is-loading{height:100vh;overflow:clip}
.boot-root{min-height:100vh;background:#f6f8fa}.workspace-reveal{opacity:0;transform:translateY(16px) scale(.988);transform-origin:50% 36%;transition:opacity .65s .12s ease,transform .85s cubic-bezier(.16,1,.3,1);min-height:100vh}.is-revealed>.workspace-reveal{opacity:1;transform:none}
@media(prefers-reduced-motion:reduce){.workspace-reveal{transform:none;transition:opacity .06s}}
</style>
