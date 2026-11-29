<script setup>
import Icon from './Icon.vue'
defineEmits(['close'])
const groups = [
  { name: '画布快捷键', rows: [
    ['编辑对象', '双击对象'],
    ['切换所选对象', 'Ctrl + 单击'],
    ['添加所选对象', 'Shift + 单击'],
    ['框选对象', '左键拖动空白 / 长按对象后拖动'],
    ['选择重叠对象', '此格对象下拉选择 / 全选此格'],
    ['选择全部对象', 'Ctrl + A'],
    ['删除所选对象', 'Delete / Backspace'],
    ['复制所选对象', 'Ctrl + D'],
    ['旋转所选对象', 'R'],
    ['平移画布', '右键拖动 / 中键拖动'],
    ['缩放画布', '鼠标滚轮'],
  ] },
  { name: '工程与输入', rows: [
    ['保存当前编辑', 'Ctrl + S'],
    ['配置仿真', 'Ctrl + Enter'],
    ['取消当前操作', 'Esc'],
    ['打开命令补全', 'Ctrl + Space'],
    ['选择补全项', '↑ / ↓'],
    ['接受补全项', 'Tab / Enter'],
  ] },
]
</script>
<template>
  <div class="modal-overlay" @mousedown.self="$emit('close')"><section class="modal shortcut-settings compact-dialog" role="dialog" aria-modal="true" aria-label="设置快捷键"><header class="modal-header"><h2>设置</h2><button class="icon-btn close-modal" aria-label="关闭设置" @click="$emit('close')"><Icon name="close" /></button></header><div class="dialog-body"><section v-for="group in groups" :key="group.name"><h3>{{ group.name }}</h3><table><tbody><tr v-for="row in group.rows" :key="row[0]"><td>{{ row[0] }}</td><td><kbd>{{ row[1] }}</kbd></td></tr></tbody></table></section></div></section></div>
</template>
<style scoped>
.shortcut-settings{width:680px}.shortcut-settings .dialog-body{padding-bottom:24px}.shortcut-settings section+section{margin-top:22px}.shortcut-settings h3{font-size:12px;font-weight:500;color:#6a7b71;margin:0 0 10px}.shortcut-settings table{width:100%;border-collapse:collapse}.shortcut-settings td{border-bottom:1px solid #edf0ed;padding:10px 0;color:#576c5f;font-size:12px}.shortcut-settings td:last-child{text-align:right}.shortcut-settings kbd{font:11px 'Segoe UI','Microsoft YaHei',sans-serif;background:none;padding:0;color:#7c8a82}
</style>
