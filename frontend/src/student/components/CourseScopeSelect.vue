<template>
  <label :for="id">课程</label>
  <select :id="id" v-model="course" class="course-scope-select" :title="items.find(item => item.course_id === course)?.title || (course ? courseName(course) : '通用问答')" :disabled="disabled"
    :aria-describedby="notice ? `${id}-notice` : undefined">
    <option value="">通用问答</option>
    <option v-if="course && !items.some(item => item.course_id === course)" :value="course" disabled>
      {{ courseName(course) }}{{ !loading && !failed ? '（不在当前目录）' : '' }}
    </option>
    <option v-for="item in items" :key="item.course_id" :value="item.course_id">{{ item.title || courseName(item.course_id) }}</option>
  </select>
  <p v-if="notice" :id="`${id}-notice`" class="chat-course-hint" :role="failed ? 'alert' : 'status'">
    {{ notice }}
    <button v-if="failed" class="retry-catalog" type="button" @click="load">重试</button>
  </p>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useCourseCatalog } from '@/composables/useCourseCatalog'
import { courseName } from '@/utils/courseNames'

defineProps<{ id: string; disabled?: boolean }>()
const course = defineModel<string>({ required: true })
const { items, loading, failed, load } = useCourseCatalog()
const notice = computed(() => {
  if (loading.value) return '正在加载课程…'
  if (failed.value) return '课程暂时无法加载。'
  return items.value.length ? '' : '当前教学空间还没有导入课程讲义。'
})
</script>

<style scoped>
.course-scope-select {
  flex: 1 1 125px;
  min-width: 0;
  max-width: min(100%, 34rem);
  text-overflow: ellipsis;
  min-height: 44px;
  padding: 0 8px;
  border: 1px solid var(--edu-border);
  border-radius: 8px;
  background: var(--edu-surface);
  color: var(--edu-ink);
  font: inherit;
  font-size: 16px;
}
.course-scope-select:disabled { color: var(--edu-muted); background: var(--edu-soft); }
.retry-catalog { min-height: 44px; border: 0; background: transparent; color: var(--edu-accent); cursor: pointer; }
</style>
