<template>
  <section class="teacher-dashboard" aria-labelledby="teacher-tasks-heading">
    <header class="section-heading">
      <div><h1 id="teacher-tasks-heading">教师工作台</h1><p>欢迎回来，查看需要处理的教学任务。</p></div>
      <div class="work-links">
        <RouterLink class="edu-link-pill" to="/teacher/courses">课程管理</RouterLink>
        <RouterLink class="edu-link-pill" to="/teacher/classes">查看学生进度</RouterLink>
        <RouterLink class="edu-link-pill" to="/teacher/exams">试卷管理</RouterLink>
        <RouterLink class="share-link" :to="{ path: '/teacher/exam-review', query: { share: '1' } }">分享试卷</RouterLink>
      </div>
    </header>

    <div class="task-counts" aria-live="polite">
      <RouterLink to="/teacher/exam-review">
        <img src="@/assets/tool-exam.svg" alt="" /><span><strong>{{ examLoading ? '…' : (examFailed ? '—' : examTotal ?? '—') }}</strong> 份待复核</span></RouterLink>
      <RouterLink to="/teacher/knowledge-pending">
        <img src="@/assets/tool-course.svg" alt="" /><span><strong>{{ knowledgeLoading ? '…' : (knowledgeFailed ? '—' : questions.length >= 100 ? '100+' : questions.length) }}</strong> 条待补充</span></RouterLink>
    </div>
    <div class="task-filters" role="group" aria-label="教学待办筛选">
      <button v-for="option in filters" :key="option.value" type="button" :aria-pressed="filter === option.value" @click="filter = option.value">{{ option.label }}</button>
    </div>

    <div class="columns" :class="{ 'columns-two': filter === 'all' }">
      <article v-if="filter !== 'knowledge'" class="panel" aria-labelledby="pending-exams-heading" :aria-busy="examLoading">
        <div class="panel-heading">
          <div>
            <h3 id="pending-exams-heading">待复核答卷</h3>
          </div>
          <RouterLink to="/teacher/exam-review" class="panel-link">查看全部 →</RouterLink>
        </div>
        <div v-if="examLoading" class="state-text" role="status"><el-skeleton :rows="3" animated /></div>
        <div v-else-if="examFailed" class="state-text state-error" role="alert">
          <span>待复核答卷加载失败。</span>
          <button type="button" class="retry-button" @click="loadExams">重试</button>
        </div>
        <template v-else>
          <p v-if="!exams.length" class="state-text">暂无待复核答卷。学生提交答卷并完成 AI 预批改后会出现。</p>
          <div v-else class="row-list">
            <RouterLink v-for="item in exams.slice(0, 3)" :key="item.submission_id" class="row exam-row" :to="{ path: '/teacher/exam-review', query: { submission_id: item.submission_id } }">
              <strong class="student-name"><span class="student-avatar" aria-hidden="true">{{ Array.from(item.student_name || '学')[0] }}</span>{{ item.student_name || '未知学员' }}</strong>
              <span class="exam-title">{{ item.exam_title }}</span>
              <span class="exam-date">{{ formatDate(item.submitted_at) }}</span>
              <span class="exam-score">AI 预评分 {{ item.pre_review?.total_score ?? '—' }} / {{ item.pre_review?.full_score ?? '—' }}</span>
              <mark>{{ item.pre_review?.needs_review_count ?? '—' }} 题待确认</mark>
              <b class="row-action">审阅 →</b>
            </RouterLink>
          </div>
        </template>
      </article>

      <article v-if="filter !== 'review'" class="panel" aria-labelledby="pending-knowledge-heading" :aria-busy="knowledgeLoading">
        <div class="panel-heading">
          <div>
            <h3 id="pending-knowledge-heading">待补充问题</h3>
          </div>
          <RouterLink to="/teacher/knowledge-pending" class="panel-link">查看全部 →</RouterLink>
        </div>
        <div v-if="knowledgeLoading" class="state-text" role="status"><el-skeleton :rows="3" animated /></div>
        <div v-else-if="knowledgeFailed" class="state-text state-error" role="alert">
          <span>待补充问题加载失败。</span>
          <button type="button" class="retry-button" @click="loadKnowledge">重试</button>
        </div>
        <template v-else>
          <p v-if="!questions.length" class="state-text">暂无待补充问题。课程问答未命中知识库时会出现。</p>
          <div v-else class="row-list">
            <RouterLink v-for="item in questions.slice(0, 3)" :key="item.id" class="row knowledge-row" :to="{ path: '/teacher/knowledge-pending', query: { pending_id: item.id } }">
              <strong class="question-text">{{ item.question }}</strong>
              <span class="question-confidence">检索置信度 {{ formatConfidence(item.confidence) }}</span>
              <b class="row-action">处理 →</b>
            </RouterLink>
          </div>
        </template>
      </article>
    </div>

  </section>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { examApi, type PendingReviewItem } from '@/teacher/api/exam'
import client from '@/api/client'

interface Question { id: string; question: string; confidence: number | null }

function formatConfidence(value: number | null) {
  return typeof value === 'number' && Number.isFinite(value) ? `${Math.round(value * 100)}%` : '暂无'
}
function formatDate(value: string) {
  const date = new Date(value)
  return value && !Number.isNaN(date.getTime()) ? date.toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' }) : '时间未知'
}

const filters = [
  { value: 'all', label: '全部' },
  { value: 'review', label: '复核' },
  { value: 'knowledge', label: '知识补充' },
] as const
const filter = ref<(typeof filters)[number]['value']>('all')

const exams = ref<PendingReviewItem[]>([])
const questions = ref<Question[]>([])
const examTotal = ref<number | null>(null)
const examLoading = ref(false)
const knowledgeLoading = ref(false)
const examFailed = ref(false)
const knowledgeFailed = ref(false)

async function loadExams() {
  examLoading.value = true
  examFailed.value = false
  try {
    const { data } = await examApi.getPendingReviews()
    exams.value = data.items
    examTotal.value = data.total
  } catch {
    examFailed.value = true
  } finally {
    examLoading.value = false
  }
}

async function loadKnowledge() {
  knowledgeLoading.value = true
  knowledgeFailed.value = false
  try {
    const { data } = await client.get<{ items: Question[] }>('/knowledge/pending')
    questions.value = data.items
  } catch {
    knowledgeFailed.value = true
  } finally {
    knowledgeLoading.value = false
  }
}

onMounted(() => { void loadExams(); void loadKnowledge() })
</script>

<style scoped>
.teacher-dashboard { max-width: 1200px; margin: 28px auto 0; color: #12254b; }
.section-heading { margin-bottom: 16px; }
.work-links { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.share-link { display: inline-flex; align-items: center; min-height: 40px; padding: 0 16px; border-radius: 10px; background: var(--edu-gradient); color: white; font-weight: 600; text-decoration: none; transition: filter 150ms ease, transform 120ms ease; }
.share-link:hover { filter: brightness(.94); text-decoration: none; }
.share-link:active { transform: scale(.98); }
.task-counts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.task-counts a { min-width: 0; display: flex; align-items: center; min-height: 44px; gap: 6px; overflow-wrap: anywhere; text-decoration: none; padding: 8px 12px; border-radius: 12px; background: var(--edu-soft); color: var(--edu-accent); }
.task-counts a + a { background: #e6f6f3; color: #087a79; }
.task-counts img { flex: none; width: 27px; height: 27px; }
.task-counts a:hover, .share-link:hover { text-decoration: underline; }
.task-counts strong { font-size: 23px; }
.task-filters { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
.task-filters button { min-height: 44px; padding: 0 12px; border: 1px solid #dce6fa; border-radius: 10px; color: #12254b; background: white; cursor: pointer; }
.task-filters button[aria-pressed="true"] { background: #087a79; border-color: #087a79; color: white; }

.columns { display: grid; gap: 18px; }
@media (min-width: 1080px) {
  .columns-two { grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: start; }
}
.panel { min-width: 0; padding: 12px 18px; border: 1px solid #e0e8f7; border-radius: 18px; background: #fff; box-shadow: 0 6px 18px #345cde0a; }
.panel-heading { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 2px; }
.panel-heading h3 { margin: 0; font-size: 19px; }
.student-avatar { display: grid; place-items: center; flex: none; width: 34px; height: 34px; border-radius: 50%; background: var(--edu-soft); color: var(--edu-accent) !important; font-weight: 700; }
.panel-link { color: var(--edu-accent); text-decoration: none; white-space: nowrap; font-weight: 600; font-size: 14px; display: inline-flex; align-items: center; min-height: 44px; padding: 0 2px; }
.row-action { color: var(--edu-accent); white-space: nowrap; font-size: 14px; }
.panel-link:hover { text-decoration: underline; }
.state-text { margin: 10px 0 0; color: var(--edu-muted); font-size: 14px; line-height: 1.7; }
.state-error { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; color: #8d2e1f; }
.retry-button { min-height: 44px; padding: 0 14px; border: 1px solid var(--edu-accent); border-radius: 8px; background: #fff; color: var(--edu-accent); font-weight: 600; cursor: pointer; }
.retry-button:hover { background: var(--edu-soft); }

.row-list { margin-top: 4px; }
.row { display: grid; align-items: center; gap: 16px; padding: 10px 2px; border-top: 1px solid #e0e8f7; color: #12254b; text-decoration: none; overflow-wrap: anywhere; }
.row:hover .row-action, .row:focus-visible .row-action { text-decoration: underline; }
.row span { color: #5b6d88; font-size: 14px; }
.row-action { color: var(--edu-accent); white-space: nowrap; font-size: 14px; }
.exam-row { grid-template-columns: minmax(100px, 1fr) minmax(120px, 1.6fr) auto auto auto auto; }
.knowledge-row { grid-template-columns: minmax(0, 1fr) auto auto; }
.question-text { min-width: 0; }
.question-confidence { white-space: nowrap; }
.student-name { display: flex; align-items: center; gap: 10px; min-width: 0; }
.student-avatar { display: grid; place-items: center; flex: none; width: 34px; height: 34px; border-radius: 50%; background: #e8efff; color: #345cde !important; font-weight: 700; }
.exam-title { min-width: 0; }
.exam-date { white-space: nowrap; }
.exam-score { white-space: nowrap; }
.exam-row mark { padding: 5px 8px; border-radius: 7px; color: #9a5900; background: #fff0d9; white-space: nowrap; font-size: 13px; justify-self: start; }


@media (max-width: 1100px) {
  .exam-date { display: none; }
  .exam-row { grid-template-columns: minmax(100px, 1fr) minmax(120px, 1.6fr) auto auto auto; }
}
@media (max-width: 760px) {
  .panel { padding: 18px; }
  .panel-heading { flex-wrap: wrap; }
  .row { grid-template-columns: minmax(0, 1fr) auto; gap: 8px 12px; }
  .exam-row .student-name { grid-column: 1; grid-row: 1; }
  .exam-row .row-action { grid-column: 2; grid-row: 1; justify-self: end; }
  .exam-row .exam-title { grid-column: 1 / -1; grid-row: 2; }
  .exam-row .exam-score { grid-column: 1 / -1; grid-row: 3; white-space: normal; }
  .exam-row mark { grid-column: 1 / -1; grid-row: 4; }
  .knowledge-row .question-text { grid-column: 1 / -1; grid-row: 1; }
  .knowledge-row .question-confidence { grid-column: 1; grid-row: 2; white-space: normal; }
  .knowledge-row .row-action { grid-column: 2; grid-row: 2; justify-self: end; }
}
</style>
