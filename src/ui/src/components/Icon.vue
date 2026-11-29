<script setup>
defineProps({ name: String, size: { type: [Number, String], default: 18 } })
const paths = {
  cube: 'm12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Zm0 9 8-4.5M12 12 4 7.5M12 12v9',
  plus: 'M12 5v14M5 12h14', play: 'm8 5 11 7-11 7V5Z',
  arrow: 'M5 12h14m-6-6 6 6-6 6', back: 'M19 12H5m6-6-6 6 6 6',
  settings: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Zm-7-2L3 9l2 3-2 3 2 3 4-1 3 3 3-3 4 1 2-3-2-3 2-3-2-3-4 1-3-3-3 3-4-1Z',
  save: 'M5 3h12l4 4v14H3V3h2Zm2 0v6h9V3M7 21v-8h10v8',
  folder: 'M3 7V4h6l3 3h9v13H3V7Z',
  chip: 'M7 7h10v10H7V7ZM9 1v4m6-4v4M9 19v4m6-4v4M1 9h4m-4 6h4m14-6h4m-4 6h4M10 10h4v4h-4v-4Z',
  close: 'm6 6 12 12M6 18 18 6', check: 'm5 12 4 4L19 6',
  more: 'M5 12h.01M12 12h.01M19 12h.01', down: 'm5 9 7 7 7-7',
  terminal: 'm4 6 6 6-6 6m8 0h8',
  chart: 'M3 3v18h18M7 15l4-5 4 3 6-8',
  info: 'M12 17v-5m0-5h.01M22 12A10 10 0 1 1 2 12a10 10 0 0 1 20 0Z',
  reset: 'M3 9a9 9 0 1 1 1 9M3 3v6h6',
  download: 'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  upload: 'M12 16V4m-5 5 5-5 5 5M4 16v5h16v-5',
  trash: 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
  copy: 'M8 8h13v13H8V8ZM4 16H3V3h13v1',
  rotate: 'M20 7a9 9 0 1 0 1 9M20 2v5h-5',
  minus: 'M5 12h14', target: 'M12 3v4m0 10v4M3 12h4m10 0h4M19 12a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z',
  clock: 'M12 7v5l3 2M22 12A10 10 0 1 1 2 12a10 10 0 0 1 20 0Z',
  layers: 'm12 3 10 5-10 5L2 8l10-5Zm-10 9 10 5 10-5M2 16l10 5 10-5',
  search: 'M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14Zm5 12 6 6',
}
</script>
<template><svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="paths[name] || paths.cube" /></svg></template>
