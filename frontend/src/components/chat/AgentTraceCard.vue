<template>
  <details v-if="steps.length" class="trace-card">
    <summary>
      <span class="trace-title">多 Agent 协作轨迹</span>
      <span class="trace-count">{{ steps.length }} 步 · {{ totalDuration }} ms</span>
      <span class="trace-agents" aria-label="参与的 Agent">
        <span v-for="agent in agents" :key="agent" class="agent-badge">{{ agentLabel(agent) }}</span>
      </span>
    </summary>
    <ol class="trace-list">
      <li v-for="(step, index) in steps" :key="`${step.agent}-${step.node}-${index}`" class="trace-step">
        <span class="trace-marker" aria-hidden="true">{{ index + 1 }}</span>
        <div class="trace-body">
          <div class="trace-heading"><strong>{{ step.title || step.node }}</strong><span class="trace-duration">{{ step.duration_ms }} ms</span></div>
          <div class="trace-agent">{{ agentLabel(step.agent) }} · {{ step.status }}</div>
          <p v-if="step.summary">{{ step.summary }}</p>
          <div v-if="step.tools.length" class="trace-tools">
            <span v-for="tool in step.tools" :key="tool" class="tool-tag">{{ tool }}</span>
          </div>
        </div>
      </li>
    </ol>
  </details>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { AgentTraceStep } from '@/composables/useSSEChat'

const props = defineProps<{ steps: AgentTraceStep[] }>()
const totalDuration = computed(() => props.steps.reduce((sum, step) => sum + (Number(step.duration_ms) || 0), 0))
const agents = computed(() => [...new Set(props.steps.map(step => step.agent).filter(Boolean))])
function agentLabel(agent: string) {
  const labels: Record<string, string> = {
    supervisor: 'Supervisor',
    qa_agent: 'QA Agent',
    exam_agent: 'Exam Agent',
    teaching_copilot: 'Teaching Copilot',
    learning_advisor: '学习顾问',
    career_coach: '就业教练',
  }
  return labels[agent] || agent
}
</script>

<style scoped>
.trace-card { margin: 0 0 10px; border: 1px solid var(--edu-border); border-radius: 10px; background: var(--edu-soft, #f1f7f4); color: var(--edu-ink); font-size: 13px; }
summary { display: flex; align-items: center; gap: 8px; min-height: 42px; padding: 0 11px; cursor: pointer; list-style: none; }
summary::-webkit-details-marker { display: none; }
.trace-title { font-weight: 700; }
.trace-count { color: var(--edu-muted); white-space: nowrap; }
.trace-agents { display: flex; flex-wrap: wrap; gap: 4px; margin-inline-start: auto; justify-content: flex-end; }
.agent-badge, .tool-tag { border: 1px solid var(--edu-border); border-radius: 999px; padding: 2px 7px; background: var(--edu-surface, #fff); color: var(--edu-accent); font-size: 11px; }
.trace-list { margin: 0; padding: 0 11px 10px 18px; list-style: none; }
.trace-step { display: flex; gap: 9px; padding: 8px 0; border-top: 1px solid var(--edu-border); }
.trace-marker { display: grid; place-items: center; width: 21px; height: 21px; flex: none; border-radius: 50%; background: var(--edu-accent); color: #fff; font-size: 11px; }
.trace-body { min-width: 0; flex: 1; }
.trace-heading { display: flex; justify-content: space-between; gap: 8px; }
.trace-heading strong, .trace-body p { overflow-wrap: anywhere; }
.trace-duration, .trace-agent { color: var(--edu-muted); font-size: 11px; }
.trace-body p { margin: 3px 0; line-height: 1.45; }
.trace-tools { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 5px; }
.tool-tag { color: var(--edu-ink); }
:global([data-role='teacher']) .trace-card { border-color: #a8d9cf; }
:global([data-role='teacher']) .trace-marker { background: #168b79; }
@media (prefers-reduced-motion: no-preference) { .trace-card { transition: border-color 150ms ease, background-color 150ms ease; } }
@media (max-width: 600px) { summary { align-items: flex-start; flex-wrap: wrap; padding-block: 8px; } .trace-agents { margin-inline-start: 0; width: 100%; justify-content: flex-start; } }
</style>
