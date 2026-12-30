<template>
  <ol class="stage-bar" aria-label="面试进度">
    <li
      v-for="(stage, i) in stages"
      :key="stage.key"
      class="stage-item"
      :aria-current="stage.key === current ? 'step' : undefined"
      :class="{
        done: stageOrder.indexOf(stage.key) < currentIndex,
        active: stage.key === current,
        pending: stageOrder.indexOf(stage.key) > currentIndex,
      }"
    >
      <div class="stage-dot">
        <el-icon v-if="stageOrder.indexOf(stage.key) < currentIndex"><Check /></el-icon>
        <span v-else>{{ i + 1 }}</span>
      </div>
      <div class="stage-label">{{ stage.label }}</div>
      <div v-if="i < stages.length - 1" class="stage-line" />
    </li>
  </ol>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Check } from '@element-plus/icons-vue'

const stages = [
  { key: 'warmup', label: '热身' },
  { key: 'tech_base', label: '技术基础' },
  { key: 'project', label: '项目深挖' },
  { key: 'closing', label: '总结' },
]

const stageOrder = stages.map(s => s.key)

const props = defineProps<{ current: string }>()

const currentIndex = computed(() => stageOrder.indexOf(props.current))
</script>

<style scoped>
.stage-bar {
  display: flex;
  align-items: center;
  padding: 4px 0;
  margin: 0;
  list-style: none;
  position: relative;
}
.stage-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  position: relative;
  flex: 1;
}
.stage-dot {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 500;
  border: 2px solid #d9d9d9;
  background: #fff;
  color: #526580;
  z-index: 1;
  transition: background-color 220ms ease, border-color 220ms ease, color 220ms ease, box-shadow 220ms ease;
}
.stage-item.done .stage-dot {
  background: #137360;
  border-color: #137360;
  color: #fff;
}
.stage-item.active .stage-dot {
  background: #345cde;
  border-color: #345cde;
  color: #fff;
  box-shadow: 0 0 0 4px rgba(52, 92, 222, .18);
  animation: stage-pulse 2s ease-in-out infinite;
}
@keyframes stage-pulse {
  0%, 100% { box-shadow: 0 0 0 4px rgba(52, 92, 222, .14); }
  50% { box-shadow: 0 0 0 7px rgba(52, 92, 222, .06); }
}
.stage-label {
  font-size: 12px;
  margin-top: 4px;
  color: #526580;
}
.stage-item.active .stage-label { color: #345cde; font-weight: 500; }
.stage-item.done .stage-label { color: #137360; }
.stage-line {
  position: absolute;
  top: 14px;
  left: 50%;
  width: 100%;
  height: 2px;
  background: #d9d9d9;
  z-index: 0;
  transition: background-color 260ms ease;
}
.stage-item.done .stage-line { background: #137360; }
@media (prefers-reduced-motion: reduce) {
  .stage-item.active .stage-dot { animation: none; }
  .stage-dot, .stage-line { transition: none; }
}
</style>
