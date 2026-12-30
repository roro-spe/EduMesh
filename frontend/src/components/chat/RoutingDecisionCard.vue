
<template>
  <details class="routing-card">
    <summary>
      <el-icon aria-hidden="true"><Connection /></el-icon>
      <strong>{{ outcome }}</strong>
      <span class="details-label">查看依据</span>
    </summary>
    <p v-if="reason">{{ reason }}</p>
    <p class="confidence">意图置信度 {{ Math.round(confidence * 100) }}%</p>
  </details>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Connection } from '@element-plus/icons-vue'

const props = defineProps<{
  agentType: string
  agentDisplay: string
  confidence: number
  reason: string
  executionMode: string
}>()

const outcome = computed(() => {
  if (props.executionMode === 'pipeline') return '为你规划下一步'
  if (props.executionMode === 'clarify') return '需要补充信息'
  const labels: Record<string, string> = {
    qa: '课程问答', exam: '答卷与成绩', resume: '简历审查', interview: '模拟面试',
  }
  return '已识别为' + (labels[props.agentType] || props.agentDisplay || '学习咨询')
})
</script>

<style scoped>
.routing-card { border: 1px solid var(--edu-border); border-radius: 9px; margin-bottom: 10px; background: #f1f7f4; color: var(--edu-ink); font-size: 13px; }
summary { display: flex; align-items: center; gap: 7px; min-height: 44px; padding: 0 11px; border-radius: inherit; cursor: pointer; overflow-wrap: anywhere; }
summary::-webkit-details-marker { display: none; }
summary .el-icon { flex: none; color: var(--edu-accent); }
.details-label { margin-left: auto; flex: none; color: var(--edu-accent); text-decoration: underline; text-underline-offset: 3px; }
p { margin: 0; padding: 0 11px 8px; line-height: 1.55; overflow-wrap: anywhere; }
.confidence { color: var(--edu-muted); font-size: 12px; }
</style>
