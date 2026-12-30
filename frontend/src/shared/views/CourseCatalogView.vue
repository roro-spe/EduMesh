<template>
  <section class="course-catalog" aria-labelledby="catalog-heading">
    <header class="catalog-header">
      <img :src="courseIcon" alt="" />
      <div>
        <h1 id="catalog-heading">{{ activeCourse ? (activeCourse.title || courseName(activeCourse.course_id)) : '课程' }}</h1>
        <p v-if="!courseId">选择课程，阅读讲义或打开课程问答。</p>
      </div>
      <RouterLink v-if="courseId" class="header-link edu-link-pill" :to="{ name: 'courses' }">返回课程目录</RouterLink>
      <RouterLink v-else class="header-link edu-link-pill" :to="{ name: 'qa' }">进入通用问答</RouterLink>
    </header>

    <div v-if="loading" class="catalog-state" role="status"><el-skeleton :rows="3" animated /></div>
    <div v-else-if="failed" class="catalog-state" role="alert">
      课程暂时无法加载。
      <el-button @click="load">重试</el-button>
    </div>
    <template v-else-if="courseId">
      <CourseReader v-if="activeCourse" :key="courseId" :course-id="courseId" />
      <p v-else class="catalog-state" role="alert">这门课程未开放或已下架，请返回课程目录。</p>
    </template>
    <p v-else-if="!items.length" class="catalog-state">当前教学空间还没有导入课程讲义。</p>
    <CourseFilters v-else v-slot="{ results }" :items="items">
    <ul class="course-list">
      <li v-for="item in results" :key="item.course_id">
        <article class="course-card">
          <h2>{{ item.title || courseName(item.course_id) }}</h2>
          <p v-if="item.description">{{ item.description }}</p>
          <p>{{ item.document_count }} {{ item.title ? '个章节 · 班级课程 · 已发布' : '份讲义 · 教学空间公开' }}</p>
          <div class="course-actions">
            <RouterLink class="course-action edu-link-pill" :to="{ name: 'courses', query: { course_id: item.course_id } }">查看课程内容</RouterLink>
            <RouterLink class="course-action edu-link-pill primary-pill" :to="{ name: 'qa', query: { course_id: item.course_id } }">
              进入课程问答 <el-icon aria-hidden="true"><ArrowRight /></el-icon>
            </RouterLink>
          </div>
        </article>
      </li>
    </ul>
    </CourseFilters>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowRight } from '@element-plus/icons-vue'
import courseIcon from '@/assets/tool-course.svg'
import { useCourseCatalog } from '@/composables/useCourseCatalog'
import { courseName } from '@/utils/courseNames'
import CourseFilters from '@/components/shared/CourseFilters.vue'
import CourseReader from './CourseReader.vue'

const route = useRoute()
const { items, loading, failed, load } = useCourseCatalog()
const courseId = computed(() => typeof route.query.course_id === 'string' ? route.query.course_id : '')
const activeCourse = computed(() => items.value.find(item => item.course_id === courseId.value))
</script>

<style scoped>
.course-catalog { max-width: 1120px; margin: 0 auto; color: var(--edu-ink); }
.catalog-header { display: flex; align-items: center; flex-wrap: wrap; gap: 14px; margin-bottom: 18px; }
.catalog-header img { width: 54px; height: 54px; padding: 10px; border-radius: 14px; background: var(--edu-soft); }
.catalog-header h1, .catalog-header p { margin: 0; overflow-wrap: anywhere; }
.catalog-header p { color: var(--edu-muted); margin-top: 5px; }
.header-link { color: var(--edu-accent); margin-left: auto; }
.course-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 14px; margin: 0; padding: 0; list-style: none; }
.course-card, .catalog-state { padding: 20px; border: 1px solid var(--edu-border); border-radius: 14px; background: var(--edu-surface); }
.course-card { display: flex; flex-direction: column; min-height: 122px; height: 100%; box-sizing: border-box; overflow-wrap: anywhere; }
.course-card h2 { margin: 0; font-size: 18px; }
.course-card p { margin: 6px 0 10px; color: var(--edu-muted); }
.course-actions { margin-top: auto; padding-top: 10px; display: flex; flex-wrap: wrap; gap: 8px; }
.course-action.primary-pill { background: var(--edu-soft); border-color: transparent; }
.header-link { margin-left: auto; }
@media (max-width: 520px) { .header-link { margin-left: 0; } }
</style>
