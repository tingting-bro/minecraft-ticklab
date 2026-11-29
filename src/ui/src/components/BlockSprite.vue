<script setup>
import { computed } from 'vue'
import { directions } from '../lib'
const props = defineProps({ type: { type: String, default: 'impulse' }, facing: { type: String, default: 'east' }, conditional: Boolean, size: { type: Number, default: 44 } })
const rotation = computed(() => (directions.indexOf(props.facing) * 90) + 'deg')
</script>
<template><div class="block-sprite" :class="[type, { conditional }]" :style="{ width: size + 'px', height: size + 'px' }"><div class="sprite-rim"><div class="sprite-face"><span class="sprite-arrow" :style="{ transform: `rotate(${rotation})` }">➜</span><i class="sprite-corner a"></i><i class="sprite-corner b"></i><i class="sprite-corner c"></i><i class="sprite-corner d"></i></div></div></div></template>
