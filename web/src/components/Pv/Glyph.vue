<template>
  <svg class="pv-glyph" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true">
    <path :d="paths[name] || paths.dashboard" />
  </svg>
</template>

<script setup>
defineProps({ name: {type: String, required: true} })
// 导航与任务操作共用 24 × 24 线性图标
const paths = {
  dashboard:'M3 4h7v7H3z M14 4h7v4h-7z M3 15h7v5H3z M14 12h7v8h-7z',
  'pv-gis':'M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2z M9 3v16 M15 5v16',
  chart:'M2 12h5l3-8 4 16 3-8h5',
  'pv-drone':'M8 8L5.5 5.5m13 0L16 8 M8 16l-2.5 2.5m13 0L16 16 M9.5 5.5a4 4 0 1 0-4 4 M14.5 5.5a4 4 0 1 1 4 4 M5.5 14.5a4 4 0 1 0 4 4 M18.5 14.5a4 4 0 1 1-4 4 M9 8h6q1 0 1 1v6q0 1-1 1H9q-1 0-1-1V9q0-1 1-1z M12 12h.01',
  'pv-ai':'M3 8V4h5 M16 4h5v4 M21 16v4h-5 M8 20H3v-4 M12 6q.8 5.2 6 6-5.2.8-6 6-.8-5.2-6-6 5.2-.8 6-6z',
  form:'M9 5H5v16h14V5h-4 M9 3h6v4H9z M8.5 12h7 M8.5 16h4',
  phone:'M8 2.5h8q2 0 2 2v15q0 2-2 2H8q-2 0-2-2v-15q0-2 2-2z M11 18.5h2',
  'pv-route':'M7 6a2.5 2.5 0 1 0 0 .01 M22 18a2.5 2.5 0 1 0 0 .01 M7 6h10a3 3 0 0 1 0 6H7a3 3 0 0 0 0 6h10',
  'pv-clean':'M12 2C10 6 5 10 5 14a7 7 0 0 0 14 0c0-4-5-8-7-12z M9 14q0 3 3 3',
  money:'M3 20V4 M3 20h18 M6 15l5-6 4 3 6-8 M16 4h5v5',
  slider:'M4 6h4m4 0h8 M4 12h10m4 0h2 M4 18h3m4 0h9 M12 6a2 2 0 1 1-4 0 2 2 0 0 1 4 0 M18 12a2 2 0 1 1-4 0 2 2 0 0 1 4 0 M11 18a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
  documentation:'M5 3h9l5 5v13H5z M14 3v6h5 M9 17v-3 M12 17v-6 M15 17v-2',
  'tree-table':'M3 4h18v16H3z M3 10h18 M3 15h18 M10 10v10',
  upload:'M3 15v5h18v-5 M12 16V3m-6 6 6-6 6 6',
  link:'M8 12L5 15a3.5 3.5 0 1 0 5 5l4-4 M10 8l4-4a3.5 3.5 0 1 1 5 5l-3 3 M9 15l6-6',
  guide:'M2 4h20v13H2z M10 8l4 2.5-4 2.5z M12 17v4 M8 21h8',
  user:'M16 8a4 4 0 1 0-8 0 4 4 0 0 0 8 0 M4 21a8 7 0 1 1 16 0',
  peoples:'M13 8a4 4 0 1 0-8 0 4 4 0 0 0 8 0 M2 20a7 6 0 1 1 14 0 M16 5a3 3 0 0 1 0 6 M18 14q4 1 4 6',
  message:'M4 4h16v13H9l-5 4z M8 9h8 M8 12h5',
  log:'M5 8H1V4 M2 8a10 10 0 1 1 0 8 M12 6v6l4 2',
  system:'M9 4l1-2h4l1 2 2 1 2 0 2 4-1 2v2l1 2-2 4h-2l-2 1-1 2h-4l-1-2-2-1H5l-2-4 1-2v-2L3 9l2-4h2z M16 12a4 4 0 1 0-8 0 4 4 0 0 0 8 0',
  switch:'M3 7a4 4 0 0 1 4-4h10a4 4 0 0 1 0 8H7a4 4 0 0 1-4-4z M7 7h.01 M3 17h18 M16 14v6',
  search:'M18 10.5a7.5 7.5 0 1 0-15 0 7.5 7.5 0 0 0 15 0 M16 16l5 5',
  down:'M6 9l6 6 6-6',
  right:'M9 5l7 7-7 7',
  arrow:'M4 12h16m-7-7 7 7-7 7',
  jump:'M6 18L18 6 M7 6h11v11',
  pin:'M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0z M15 10a3 3 0 1 0-6 0 3 3 0 0 0 6 0',
  power:'M14 2L4 14h7l-1 8 10-13h-7z',
  loss:'M3 5l7 7 4-4 7 9 M14 17h7v-7',
  bell:'M3 17h18l-2-4v-3a7 7 0 0 0-14 0v3z M10 20q2 3 4 0',
  alert:'M11 4Q12 2 13 4L22 19Q23 21 20 21H4Q1 21 2 19z M12 9v5 M12 17h.01',
  safe:'M12 2l8 3v6q0 7-8 11-8-4-8-11V5z M8 12l3 3 5-6',
  moon:'M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z',
  sun:'M17 12a5 5 0 1 0-10 0 5 5 0 0 0 10 0 M12 2v2m0 16v2 M2 12h2m16 0h2 M5 5l1 1m12 12 1 1 M5 19l1-1M18 6l1-1',
  menu:'M3 4h18v16H3z M9 4v16',
  type:'M2 7V4h13v3 M8.5 4v16 M5 20h7 M15 13v-2h7v2 M18.5 11v9 M16 20h5',
  fullscreen:'M3 9V4h5 M16 4h5v5 M21 15v5h-5 M8 20H3v-5'
}
</script>

<style scoped>
.pv-glyph { width:1.25em; height:1.25em; flex:none; display:inline-block; vertical-align:middle; }
</style>
