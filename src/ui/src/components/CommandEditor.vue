<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, toRaw, useAttrs, watch } from 'vue'
import { applyCompletion, completionPermissionLabel, completionSupportLabel, normalizeCommandPaste } from '../commandCompletion.js'
import { preloadCompletion, updateCompletionScene, requestCompletion, releaseCompletionScene, completionSceneSnapshot } from '../completionClient.js'

defineOptions({ inheritAttrs: false })
const props = defineProps({
  modelValue: { type: String, default: '' },
  catalog: { type: Object, default: null },
  blocks: { type: Array, default: () => [] },
  entities: { type: Array, default: () => [] },
  scoreboards: { type: Array, default: () => [] },
  resources: { type: Object, default: () => ({}) },
  multiline: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue'])
const attrs = useAttrs()
const input = ref(null), menu = ref(null), candidates = shallowRef([]), active = ref(0), composing = ref(false)
const currentDefinition = shallowRef(null), parameterHints = shallowRef([])
const position = ref({ left: '0px', top: '0px', width: '280px', maxHeight: '240px' })
const menuId = `command-completions-${crypto.randomUUID()}`
const visible = computed(() => candidates.value.length > 0)
const activeCandidate = computed(() => candidates.value[active.value])
const registeredCount = computed(() => props.catalog?.commands?.filter(command => command.registered && !command.canonical_name).length ?? 0)
const runtimeCount = computed(() => props.catalog?.commands?.filter(command => command.runtime_registered && !command.canonical_name).length ?? 0)
const conditionalCount = computed(() => props.catalog?.commands?.filter(command => command.runtime_registered === false && !command.canonical_name).length ?? 0)
let frame = 0, refreshFrame = 0, refreshTimer, generation = 0, disposed = false, sceneDirty = true, sceneSnapshot, sceneEpoch
const client = menuId

function close() { generation++; clearTimeout(refreshTimer); cancelAnimationFrame(refreshFrame); candidates.value = []; active.value = 0 }

function locateMenu() {
  const element = input.value
  if (!element || !visible.value || typeof window === 'undefined') return
  const rect = element.getBoundingClientRect(), css = getComputedStyle(element)
  const lineHeight = Number.parseFloat(css.lineHeight) || Number.parseFloat(css.fontSize) * 1.6
  let caretTop = rect.bottom - lineHeight
  // Mirroring a huge batch forces expensive text layout. Anchor its popup to
  // the visible editor edge instead; completion itself still uses the caret.
  if (element.selectionStart <= 8192) {
  const mirror = document.createElement('div')
  const properties = ['boxSizing', 'fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'letterSpacing', 'lineHeight', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth', 'tabSize', 'textIndent', 'textTransform']
  for (const property of properties) mirror.style[property] = css[property]
  Object.assign(mirror.style, { position: 'fixed', top: '0', left: '-10000px', width: `${rect.width}px`, height: 'auto', visibility: 'hidden', whiteSpace: 'pre-wrap', overflowWrap: 'break-word', borderStyle: 'solid' })
  mirror.textContent = element.value.slice(0, element.selectionStart)
  const marker = document.createElement('span')
  marker.textContent = '\u200b'
  mirror.appendChild(marker)
  document.body.appendChild(mirror)
  caretTop = Math.max(rect.top, Math.min(rect.bottom - lineHeight, rect.top + marker.offsetTop - element.scrollTop))
  mirror.remove()
  }
  const width = Math.max(180, Math.min(390, Math.max(rect.width, 260), window.innerWidth - 20))
  const left = Math.max(10, Math.min(rect.left, window.innerWidth - width - 10))
  const below = window.innerHeight - caretTop - lineHeight - 12
  const height = Math.min(254, Math.max(94, below >= 140 ? below : caretTop - 16))
  const top = below >= 140 ? caretTop + lineHeight + 5 : Math.max(10, caretTop - height - 5)
  position.value = { left: `${left}px`, top: `${top}px`, width: `${width}px`, maxHeight: `${height}px` }
}

function positionSoon() {
  cancelAnimationFrame(frame)
  frame = requestAnimationFrame(locateMenu)
}

async function refresh(force = false) {
  const element = input.value
  if (!element || composing.value || document.activeElement !== element) return close()
  if (!force && !element.value.trim()) return close()
  const ticket = ++generation, text = element.value, caret = element.selectionStart, selectionEnd = element.selectionEnd
  try {
    const ready = await preloadCompletion(toRaw(props.catalog))
    if (disposed || ticket !== generation) return
    if (sceneDirty || sceneEpoch !== ready.epoch) {
      sceneDirty = false
      // One scene snapshot per change, never a full scene scan per paste/key.
      const scene = sceneSnapshot ?? completionSceneSnapshot(client, props)
      await updateCompletionScene(scene)
      sceneEpoch = ready.epoch
    }
    const result = await requestCompletion({ client, text, caret, selectionEnd })
    if (disposed || ticket !== generation || document.activeElement !== element || composing.value || element.value !== text || element.selectionStart !== caret || element.selectionEnd !== selectionEnd) return
    currentDefinition.value = result.currentDefinition
    parameterHints.value = result.parameterHints
    candidates.value = result.candidates; active.value = 0
    await nextTick(); positionSoon()
  } catch { sceneDirty = true; if (ticket === generation) close() }
}

function refreshSoon(force = false) {
  close()
  refreshFrame = requestAnimationFrame(() => { refreshTimer = setTimeout(() => refresh(force), 70) })
}

function onInput(event) {
  if (composing.value || event.isComposing) return
  emit('update:modelValue', event.target.value)
  refreshSoon()
}

function onCompositionStart() { composing.value = true; close() }
function onCompositionEnd(event) { composing.value = false; onInput(event) }

async function accept(item) {
  const element = input.value
  if (!element || !item || composing.value) return
  const replacement = applyCompletion(element.value, item)
  close()
  element.value = replacement.text
  emit('update:modelValue', replacement.text)
  element.focus({ preventScroll: true })
  element.setSelectionRange(replacement.caret, replacement.caret)
  await nextTick()
  element.setSelectionRange(replacement.caret, replacement.caret)
}

function move(delta) {
  active.value = (active.value + delta + candidates.value.length) % candidates.value.length
  nextTick(() => menu.value?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' }))
}

function onKeydown(event) {
  if (composing.value || event.isComposing || event.keyCode === 229) return
  if (event.ctrlKey && (event.code === 'Space' || event.key === ' ')) {
    event.preventDefault(); event.stopPropagation(); refreshSoon(true); return
  }
  if (!visible.value) return
  if (['ArrowDown', 'ArrowUp', 'Tab', 'Enter', 'Escape'].includes(event.key)) {
    event.preventDefault(); event.stopPropagation()
    if (event.key === 'Escape') close()
    else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') move(event.key === 'ArrowDown' ? 1 : -1)
    else if (event.key === 'Tab' && event.shiftKey) close()
    else accept(candidates.value[active.value])
  } else if (['ArrowLeft', 'ArrowRight', 'Home', 'End', 'PageUp', 'PageDown'].includes(event.key)) close()
}

function onPaste(event) {
  const element = input.value, raw = event.clipboardData?.getData('text/plain')
  if (!element || !raw || composing.value) return
  const start = element.selectionStart
  const lineStart = element.value.lastIndexOf('\n', start - 1) + 1
  let normalized = normalizeCommandPaste(raw, element.value.slice(lineStart, start))
  event.preventDefault()
  if (element.maxLength >= 0) normalized = normalized.slice(0, Math.max(0, element.maxLength - element.value.length + element.selectionEnd - start))
  element.setRangeText(normalized, start, element.selectionEnd, 'end')
  emit('update:modelValue', element.value)
  refreshSoon()
}

function focus() { input.value?.focus({ preventScroll: true }) }
defineExpose({ focus })

// Programmatic selection/model changes never open a popup on their own.
watch(() => props.modelValue, value => {
  if (value !== input.value?.value) {
    close()
    currentDefinition.value = null
    parameterHints.value = []
  }
})
watch(() => props.catalog, () => { sceneDirty = true; if (visible.value) refreshSoon() })
watch(() => completionSceneSnapshot(client, props), snapshot => {
  sceneSnapshot = snapshot; sceneDirty = true
  if (visible.value) refreshSoon()
}, { flush: 'post', immediate: true })
onMounted(() => {
  window.addEventListener('resize', positionSoon)
  window.addEventListener('scroll', positionSoon, true)
})
onBeforeUnmount(() => {
  disposed = true; close(); releaseCompletionScene(client)
  cancelAnimationFrame(frame)
  window.removeEventListener('resize', positionSoon)
  window.removeEventListener('scroll', positionSoon, true)
})
</script>

<template>
  <div class="command-input-shell" :class="{ 'is-multiline': multiline }">
    <textarea
      ref="input"
      v-bind="attrs"
      :value="modelValue"
      :rows="attrs.rows ?? (multiline ? 9 : 4)"
      :maxlength="attrs.maxlength ?? (multiline ? undefined : 10000)"
      :placeholder="undefined"
      :aria-label="attrs['aria-label'] ?? (multiline ? '指令列表' : '命令')"
      role="combobox"
      aria-autocomplete="list"
      aria-haspopup="listbox"
      :aria-expanded="visible"
      :aria-controls="visible ? menuId : undefined"
      :aria-activedescendant="visible ? `${menuId}-${active}` : undefined"
      autocomplete="off"
      autocapitalize="off"
      spellcheck="false"
      @input="onInput"
      @keydown="onKeydown"
      @compositionstart="onCompositionStart"
      @compositionend="onCompositionEnd"
      @paste="onPaste"
      @blur="close"
      @pointerdown="close"
      @scroll="positionSoon"
    ></textarea>
    <details v-if="currentDefinition?.syntax" class="command-signature">
      <summary>
        <span>{{ currentDefinition.name }}</span>
        <span>{{ completionSupportLabel(currentDefinition.support, currentDefinition.runtime_registered) }}</span>
        <span v-if="Number.isInteger(currentDefinition.permission)">权限 {{ currentDefinition.permission }}</span>
        <span v-if="parameterHints.length" class="command-parameter">{{ parameterHints.map(hint => `${hint.name}: ${hint.type || '参数'}${hint.optional ? '（可选）' : ''}`).join(' / ') }}</span>
      </summary>
      <p v-if="currentDefinition.description">{{ currentDefinition.description }}</p>
      <pre>{{ currentDefinition.syntax }}</pre>
    </details>
    <Teleport to="body">
      <div v-if="visible" :id="menuId" ref="menu" class="command-completion-menu" :style="position" role="listbox" aria-label="命令补全">
        <div v-if="registeredCount && candidates.some(item => item.kind === '命令')" class="completion-catalog">核心目录 {{ registeredCount }} 条<span v-if="runtimeCount"> · 当前注册 {{ runtimeCount }}</span><span v-if="conditionalCount"> · 条件分支 {{ conditionalCount }}</span></div>
        <button
          v-for="(item, index) in candidates"
          :id="`${menuId}-${index}`"
          :key="item.id"
          type="button"
          role="option"
          :aria-selected="index === active"
          :class="{ active: index === active }"
          :title="[item.description, item.syntax, completionPermissionLabel(item.permission, item.permissionName), item.canonicalName ? `别名 → ${item.canonicalName}` : ''].filter(Boolean).join('\n')"
          tabindex="-1"
          @pointerdown.prevent="accept(item)"
          @pointermove="active = index"
        >
          <span class="completion-name">{{ item.label }}</span>
          <span v-if="Number.isInteger(item.permission)" class="completion-permission" :class="{ owner: item.permission === 4 }">权限 {{ item.permission }}</span>
          <span v-if="item.support" class="completion-support" :class="[item.support, { conditional: item.runtimeRegistered === false }]">{{ completionSupportLabel(item.support, item.runtimeRegistered) }}</span>
          <span v-else class="completion-kind">{{ item.kind }}</span>
        </button>
        <div v-if="activeCandidate?.syntax" class="completion-details" role="status" aria-live="polite">
          <div v-if="activeCandidate.description" class="completion-description">{{ activeCandidate.description }}</div>
          <pre>{{ activeCandidate.syntax }}</pre>
          <span v-if="Number.isInteger(activeCandidate.permission)">{{ completionPermissionLabel(activeCandidate.permission, activeCandidate.permissionName) }}</span>
          <span v-if="activeCandidate.canonicalName"> · 别名 → {{ activeCandidate.canonicalName }}</span>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.command-input-shell{width:100%;min-width:0;position:relative}.command-input-shell>textarea{display:block;width:100%;min-height:112px;border:1px solid #dfe5ea;border-radius:6px;padding:10px 11px;background:#f9fbfa;color:#425d52;font-family:Consolas,"Cascadia Code","Microsoft YaHei",monospace;font-size:11px;line-height:1.8;resize:vertical;tab-size:2}.command-input-shell>textarea:focus{border-color:#4cae9b;box-shadow:0 0 0 3px #20957d12}.command-input-shell.is-multiline>textarea{min-height:205px}.command-completion-menu{position:fixed;z-index:250;overflow:auto;border:1px solid #cdded6;border-radius:7px;padding:4px;background:#fff;box-shadow:0 8px 28px #183a302b;font-family:Inter,"Segoe UI","Microsoft YaHei",sans-serif;scrollbar-width:thin;scrollbar-color:#cddcd4 transparent}.command-completion-menu>button{width:100%;display:flex;align-items:center;gap:10px;min-height:30px;margin:0;border:0;border-radius:4px;padding:6px 8px;background:transparent;color:#4a6057;text-align:left;cursor:pointer}.command-completion-menu>button.active{background:#eaf5ee;color:#23664e}.completion-name{min-width:0;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-family:Consolas,"Cascadia Code","Microsoft YaHei",monospace;font-size:11px;line-height:1.5}.completion-kind,.completion-support{flex-shrink:0;font-size:8px;line-height:1.5;white-space:nowrap;color:#8a9c92}.completion-support{padding:1px 4px;border-radius:3px;background:#f0f5f1;color:#6c947b}.completion-support.partial{background:#f8f3e9;color:#ad9565}
.completion-support.registered{background:#edf1f8;color:#7185a4}.completion-permission{flex-shrink:0;font-size:8px;white-space:nowrap;color:#8b9b94}.completion-permission.owner{color:#a67c41}.completion-catalog{position:sticky;top:-4px;background:#fff;padding:5px 8px 7px;border-bottom:1px solid #edf1ee;font-size:9px;color:#7f9289;z-index:1}.completion-details{position:sticky;bottom:-4px;padding:8px;border-top:1px solid #e3ece7;background:#f7faf8;color:#7c9085;font-size:9px;line-height:1.6;max-height:115px;overflow:auto}.completion-details pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:10px;color:#476b59;margin:4px 0}.completion-description{color:#627e70}
.command-signature{margin-top:6px;border:1px solid #e3ece7;border-radius:5px;padding:6px 8px;background:#f7faf8;color:#748b7e;font-size:9px;line-height:1.7}.command-signature summary{cursor:pointer;display:flex;align-items:baseline;gap:9px;flex-wrap:wrap}.command-signature summary>span:first-child{font-family:Consolas,monospace;color:#476b59}.command-parameter{color:#a38b60;overflow-wrap:anywhere}.command-signature p{margin:6px 0}.command-signature pre{font-size:10px;white-space:pre-wrap;overflow-wrap:anywhere;max-height:180px;overflow:auto;margin:6px 0 0}
</style>
