<template>
  <section role="search" aria-label="筛选课程" class="filters">
    <label class="keyword">搜索课程
      <input ref="search" v-model="query" type="search" :placeholder="managed ? '输入课程名称' : '输入课程名称或简介'" />
    </label>
    <label v-if="managed">发布状态
      <select v-model="status">
        <option value="">全部状态</option>
        <option value="live">已发布</option>
        <option value="draft">草稿</option>
        <option value="withdrawn">已下架</option>
      </select>
    </label>
    <label>课程归属
      <select v-model="owner">
        <option value="">全部归属</option>
        <template v-if="managed">
          <option value="unassigned">未关联班级</option>
          <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.name }}</option>
        </template>
        <template v-else>
          <option value="class">班级课程</option>
          <option value="public">公共讲义</option>
        </template>
      </select>
    </label>
    <label>{{ managed ? '章节数量' : '章节或讲义数量' }}
      <select v-model="size">
        <option value="">全部数量</option>
        <option v-if="managed" value="empty">暂无章节</option>
        <option value="short">1–3</option>
        <option value="medium">4–10</option>
        <option value="long">11 及以上</option>
      </select>
    </label>
    <div class="summary">
      <span role="status">{{ results.length }} / {{ items.length }} 门课程</span>
      <button v-if="query || status || owner || size" type="button" @click="reset">{{ query && !status && !owner && !size ? '清除搜索' : '重置筛选' }}</button>
    </div>
  </section>
  <p v-if="!results.length" class="no-results" role="status">没有匹配的课程。请调整关键词或筛选条件。</p>
  <slot v-else :results="results" />
</template>

<script setup lang="ts" generic="T extends CatalogCourse | CourseSummary">
import { computed, ref } from 'vue'
import type { CourseSummary } from '@/teacher/api/courses'
import type { CatalogCourse } from '@/composables/useCourseCatalog'
import { courseName } from '@/utils/courseNames'

const props = defineProps<{ items: T[]; managed?: boolean; rooms?: { id: string; name: string }[] }>()
const query = ref(''), status = ref(''), owner = ref(''), size = ref('')
const search = ref<HTMLInputElement>()
const results = computed(() => {
  const keyword = query.value.trim().toLocaleLowerCase()
  return props.items.filter(item => {
    const count = 'chapter_count' in item ? item.chapter_count : item.document_count
    if (size.value === 'empty' && count !== 0) return false
    if (size.value === 'short' && (count < 1 || count > 3)) return false
    if (size.value === 'medium' && (count < 4 || count > 10)) return false
    if (size.value === 'long' && count < 11) return false
    if ('is_published' in item) {
      const state = item.is_published ? 'live' : item.published_at ? 'withdrawn' : 'draft'
      if (status.value && state !== status.value) return false
      if (owner.value === 'unassigned' ? item.class_ids.length : owner.value && !item.class_ids.includes(owner.value)) return false
      return item.title.toLocaleLowerCase().includes(keyword)
    }
    if (owner.value && owner.value !== (item.title ? 'class' : 'public')) return false
    return [item.title, item.description, courseName(item.course_id)].some(value => value?.toLocaleLowerCase().includes(keyword))
  })
})
function reset() {
  query.value = status.value = owner.value = size.value = ''
  search.value?.focus()
}
</script>

<style scoped>
.filters { display: flex; gap: 12px; align-items: end; flex-wrap: wrap; padding: 16px; margin-bottom: 16px; background: var(--edu-surface); border: 1px solid var(--edu-border); border-radius: 14px; }
label { flex: 1 1 132px; min-width: 0; display: grid; gap: 6px; font-size: 13px; font-weight: 600; }
.keyword { flex: 2 1 220px; }
input, select { min-width: 0; width: 100%; height: 44px; box-sizing: border-box; font-size: 16px; font-weight: 400; color: var(--edu-ink); background: var(--edu-surface); padding: 0 10px; border: 1px solid var(--edu-border); border-radius: 9px; }
.summary { display: flex; gap: 12px; min-height: 44px; align-items: center; color: var(--edu-muted); font-size: 13px; }
button { min-height: 44px; padding: 0; border: 0; background: transparent; color: var(--edu-accent); cursor: pointer; }
.no-results { text-align: center; padding: 30px 8px; color: var(--edu-muted); }
@media (max-width: 520px) { .keyword { flex-basis: 100%; } .summary { width: 100%; justify-content: space-between; min-height: 24px; } }
</style>
