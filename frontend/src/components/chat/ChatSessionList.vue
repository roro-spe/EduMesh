
<template>
  <section class="session-list" aria-label="会话列表">
    <el-button :icon="Plus" class="new-session" @click="emit('create')">新建会话</el-button>
    <div v-for="group in groups" :key="group.label">
      <h2 class="session-date">{{ group.label }}</h2>
      <ul :aria-label="group.label">
      <li v-for="session in group.sessions" :key="session.id" :class="{ selected: currentId === session.id }">
        <button class="select-session" type="button" :aria-current="currentId === session.id ? 'true' : undefined"
          :title="session.name" @click="emit('select', session.id)">
          <el-icon aria-hidden="true"><ChatDotRound /></el-icon>
          <span>{{ session.name }}</span>
          <span v-if="session.id === activeId" class="running">回答中</span>
        </button>
        <button type="button" class="remove-session" :aria-label="'移出会话：' + session.name"
          :disabled="session.id === activeId" @click="emit('remove', session.id)">
          <el-icon aria-hidden="true"><Close /></el-icon>
        </button>
      </li>
      </ul>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ChatDotRound, Close, Plus } from '@element-plus/icons-vue'
import { chatDateLabel } from './chatDates'

interface SessionSummary {
  id: string
  name: string
  activityAt?: number
}

const props = defineProps<{ sessions: SessionSummary[]; currentId: string; activeId?: string }>()
const emit = defineEmits<{ create: []; select: [id: string]; remove: [id: string] }>()
const groups = computed(() => {
  const byDate = new Map<string, SessionSummary[]>()
  const latestFirst = [...props.sessions].sort((a, b) => (b.activityAt ?? 0) - (a.activityAt ?? 0))
  for (const session of latestFirst) {
    const label = session.activityAt ? chatDateLabel(session.activityAt) : '未标记日期'
    const group = byDate.get(label) ?? []
    group.push(session)
    byDate.set(label, group)
  }
  return Array.from(byDate, ([label, sessions]) => ({ label, sessions }))
})
</script>

<style scoped>
.session-list { min-width: 0; padding: 12px; }
.new-session { width: 100%; min-height: 44px; margin-bottom: 9px; }
.session-date { margin: 10px 7px 4px; font-size: 12px; font-weight: 600; color: var(--edu-muted); }
ul { list-style: none; padding: 0; margin: 0; }
li { display: flex; align-items: center; border-radius: 8px; margin-bottom: 4px; }
li.selected { background: var(--edu-soft); }
li:hover { background: #f1f7f4; }
.select-session, .remove-session { border: 0; background: transparent; color: var(--edu-muted); cursor: pointer; margin: 0; }
.select-session { min-height: 44px; display: flex; align-items: center; flex: 1; min-width: 0; gap: 6px; padding: 5px 7px; text-align: left; }
.select-session span:not(.running) { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.selected .select-session { color: var(--edu-accent); font-weight: 650; }
.remove-session { display: grid; place-items: center; width: 44px; min-height: 44px; flex: none; border-radius: 8px; }
.remove-session:hover:not(:disabled) { color: #a3281d; }
.remove-session:disabled { opacity: .5; cursor: default; }
.running { flex: none; font-weight: 500; font-size: 11px; }
</style>
