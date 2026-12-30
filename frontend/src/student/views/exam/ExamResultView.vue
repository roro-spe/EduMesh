<template>
  <div class="exam-result">
    <header class="result-header">
      <button type="button" class="result-link" @click="returnToExam">返回答卷与成绩</button>
      <h1>批改结果</h1>
    </header>

    <div v-if="loading" class="loading-state" role="status" aria-label="正在加载批改结果">
      <el-skeleton :rows="8" animated />
    </div>

    <template v-else-if="submission">
      <el-alert v-if="errorMessage" :title="errorMessage" type="warning" :closable="false" style="margin-top: 16px" />
      <!-- 状态提示 -->
      <el-alert
        :title="statusTitle"
        :type="statusAlertType"
        :closable="false"
        style="margin: 16px 0"
      />
      <RouterLink v-if="submission.status === 'submitted' && submission.exam_id"
        :to="{ name: 'exam', query: { exam_id: submission.exam_id } }" class="result-link">
        重新提交答卷
      </RouterLink>

      <template v-if="review">
      <div class="overview-grid">
          <section class="score-card" aria-labelledby="score-heading">
            <h2 id="score-heading">最终得分</h2>
            <div class="score-num">
              {{ review.pre_review_summary?.total_score ?? '--' }}
              <span class="score-full">/ {{ review.pre_review_summary?.full_score ?? '--' }}</span>
            </div>
            <dl class="score-stats">
              <div><dt>得分率</dt><dd>{{ scoreRate }}</dd></div>
              <div><dt>满分题</dt><dd>{{ counts.full }}</dd></div>
              <div><dt>部分得分</dt><dd>{{ counts.partial }}</dd></div>
              <div><dt>未得分</dt><dd>{{ counts.none }}</dd></div>
            </dl>
          </section>
          <section class="weak-card" aria-labelledby="weak-heading">
            <h2 id="weak-heading">知识点复习</h2>
            <p v-if="review.weak_points_summary" class="weak-summary">
              {{ review.weak_points_summary }}
            </p>
            <ul v-if="review.weak_points?.length" class="weak-list">
              <li v-for="wp in review.weak_points" :key="wp.tag">
                <span><strong>{{ wp.tag }}</strong><small>涉及 {{ wp.wrong_count }} 道失分题</small></span>
                <span class="weak-actions">
                  <button type="button" class="result-link" @click="askAbout(wp.tag)">继续学习</button>
                  <button type="button" class="result-link" :disabled="taskSaving === wp.tag || taskCreated.has(wp.tag)" @click="createWeakTask(wp.tag)">
                    {{ taskCreated.has(wp.tag) ? '已加入任务' : taskSaving === wp.tag ? '保存中…' : '加入学习任务' }}
                  </button>
                </span>
              </li>
            </ul>
            <p v-else-if="!review.weak_points_summary" class="weak-summary">这份成绩没有标注需要复习的知识点。</p>
          </section>
      </div>

      <!-- 逐题详情 -->
      <el-card>
        <template #header><h2 class="details-heading">逐题批改详情</h2></template>
        <div class="question-filters" role="group" aria-label="筛选题目">
          <button v-for="option in filterOptions" :key="option.value" type="button"
            :aria-pressed="filter === option.value" @click="selectFilter(option.value)">
            {{ option.label }} {{ option.value === 'all' ? questions.length : counts[option.value] }}
          </button>
        </div>
        <p v-if="!filteredQuestions.length" class="weak-summary" role="status">
          {{ questions.length ? '当前筛选没有对应题目。' : '暂未提供逐题批改详情。' }}
        </p>
        <el-collapse v-else v-model="openQuestion" accordion>
          <el-collapse-item
            v-for="q in filteredQuestions"
            :key="q.question_id"
            :name="q.question_id"
          >
            <template #title>
              <div class="q-title">
                <span>第 {{ q.question_no }} 题（{{ questionTypeLabel(q.question_type) }}）</span>
                <el-tag
                  :type="questionStatus(q).type"
                  size="small"
                  class="q-score-tag"
                >
                  {{ questionStatus(q).label }} · {{ questionFinalScore(q) }} / {{ q.full_score }} 分
                </el-tag>
              </div>
            </template>

            <div class="q-detail">
              <div v-if="q.content" class="q-block q-stem">
                <div class="q-label">题干</div>
                <div class="q-text">{{ q.content }}</div>
              </div>
              <p v-else class="q-missing-note">题干暂未提供，无法查看题目原文。</p>
              <div class="q-answer-grid">
                <div class="q-block">
                  <div class="q-label">学员答案</div>
                  <div class="q-text">{{ q.student_answer || '（未作答）' }}</div>
                </div>
                <div v-if="q.correct_answer" class="q-block q-correct">
                  <div class="q-label">参考答案</div>
                  <div class="q-text">{{ q.correct_answer }}</div>
                </div>
              </div>
              <div class="q-block">
                <div class="q-label">AI 反馈</div>
                <div class="q-text">{{ q.ai_feedback || '暂无反馈。' }}</div>
              </div>
              <div v-if="q.teacher_comment" class="q-block teacher-comment">
                <div class="q-label">教师批注</div>
                <div class="q-text">{{ q.teacher_comment }}</div>
              </div>
              <div v-if="q.final_score !== undefined" class="q-final">
                最终得分：<b>{{ q.final_score }}</b> / {{ q.full_score }} 分
              </div>
            </div>
          </el-collapse-item>
        </el-collapse>
      </el-card>
      </template>
      <RouterLink v-else-if="submission.status === 'submitted'" class="result-link" :to="{ name: 'exam' }">返回提交答卷</RouterLink>
    </template>

    <div v-else class="error-state" role="alert"><p>{{ errorMessage || '暂无批改结果' }}</p><el-button type="primary" @click="restart">重新加载</el-button></div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onUnmounted, watch } from 'vue'
import { isAxiosError } from 'axios'
import { useRoute, useRouter } from 'vue-router'
import { examApi, type ExamSubmissionDetail } from '@/student/api/exam'
import type { ReviewDetail } from '@/api/exam'
import { useAuthStore } from '@/stores/auth'
import { setQaDraft, peekQaDraft, clearQaDraft } from '@/stores/qaDraft'
import { questionTypeLabel } from '@/utils/questionType'
import { learningApi } from '@/api/learning'

type ExamQuestion = ReviewDetail['pre_review_summary']['by_question'][number]
type ScoreGroup = 'none' | 'partial' | 'full'
type Filter = 'all' | ScoreGroup
const filterOptions: { value: Filter; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'none', label: '未得分' },
  { value: 'partial', label: '部分得分' },
  { value: 'full', label: '满分' },
]

function questionFinalScore(q: ExamQuestion) {
  return q.final_score ?? q.score
}

function scoreGroup(q: ExamQuestion): ScoreGroup | undefined {
  const final = questionFinalScore(q)
  const full = q.full_score
  if (!Number.isFinite(final) || !Number.isFinite(full) || full <= 0) return
  if (final >= full) return 'full'
  return final <= 0 ? 'none' : 'partial'
}

function questionStatus(q: ExamQuestion): { label: string; type: 'success' | 'warning' | 'info' } {
  const group = scoreGroup(q)
  if (group === 'full') return { label: '满分', type: 'success' }
  if (group === 'none') return { label: '未得分', type: 'warning' }
  if (group === 'partial') return { label: '部分得分', type: 'info' }
  return { label: '待评分', type: 'info' }
}

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const loading = ref(true)
const taskSaving = ref('')
const taskCreated = ref(new Set<string>())
const submission = ref<ExamSubmissionDetail | null>(null)
const review = computed(() => submission.value?.status === 'published' ? submission.value : null)
const filter = ref<Filter>('all')
const openQuestion = ref<string | number | (string | number)[]>('')
const questions = computed(() => review.value?.pre_review_summary?.by_question ?? [])
const counts = computed(() => {
  const result = { full: 0, partial: 0, none: 0 }
  for (const question of questions.value) {
    const group = scoreGroup(question)
    if (group) result[group]++
  }
  return result
})
const scoreRate = computed(() => {
  const summary = review.value?.pre_review_summary
  if (!summary || !Number.isFinite(summary.total_score) || !Number.isFinite(summary.full_score) || summary.full_score <= 0) return '—'
  return new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 1 }).format(summary.total_score / summary.full_score)
})
const filteredQuestions = computed(() => filter.value === 'all'
  ? questions.value
  : questions.value.filter(question => scoreGroup(question) === filter.value))
watch(questions, (items) => {
  openQuestion.value = items.find(question => scoreGroup(question) === 'none')?.question_id ?? ''
})

function selectFilter(value: Filter) {
  filter.value = value
  if (value === 'none') openQuestion.value = filteredQuestions.value[0]?.question_id ?? ''
  else if (!filteredQuestions.value.some(question => question.question_id === openQuestion.value)) openQuestion.value = ''
}

function returnToExam() {
  const previous = router.options.history.state.back
  if (typeof previous === 'string' && router.resolve(previous).name === 'exam') router.back()
  else void router.push({ name: 'exam' })
}
const errorMessage = ref('')
let generation = 0
let active = true
let pollTimer: ReturnType<typeof setTimeout> | null = null

const statusTitle = computed(() => {
  const status = submission.value?.status
  if (status === 'published') return '教师已确认发布，以下为最终成绩'
  if (status === 'pending_review') return 'AI 批改完成，等待教师复核'
  if (status === 'reviewed') return '教师已复核，等待发布'
  if (submission.value?.status === 'submitted') {
    return submission.value.error_message || '批改中断，请返回提交页重新上传答卷'
  }
  if (status === 'ai_processing') return 'AI 正在批改中，可以稍后返回查看'
  return '暂时无法确认状态，请刷新重试'
})
const statusAlertType = computed(() => {
  if (submission.value?.status === 'published') return 'success'
  if (['pending_review', 'reviewed', 'submitted'].includes(submission.value?.status || '')) return 'warning'
  return 'info'
})
function stopPoll() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null }
}
async function poll(current: number, id: string) {
  try {
    const { data } = await examApi.getSubmissionReview(id)
    if (!active || current !== generation) return
    submission.value = data
    errorMessage.value = ''
    if (data.status === 'ai_processing' || data.status === 'pending_review' || data.status === 'reviewed') {
      pollTimer = setTimeout(() => poll(current, id), 8_000)
    }
  } catch (error) {
    if (!active || current !== generation) return
    const status = isAxiosError(error) ? error.response?.status : undefined
    if (status === 401 || status === 403 || status === 404) {
      errorMessage.value = '答卷不存在或无权查看。'
      submission.value = null
    } else {
      errorMessage.value = '暂时无法更新答卷状态，正在自动重试。'
      pollTimer = setTimeout(() => poll(current, id), 8_000)
    }
  } finally {
    if (active && current === generation) loading.value = false
  }
}
async function askAbout(topic: string) {
  const userId = auth.user?.userId
  if (!userId) return
  if (peekQaDraft(userId) && !window.confirm('已有待带入课程问答的问题，是否替换？')) return
  setQaDraft(userId, `请结合例子讲解“${topic}”这个知识点。`, { source: '试卷薄弱点' })
  const courseId = review.value?.course_id
  try {
    const failure = await router.push(courseId ? { path: '/qa', query: { course_id: courseId } } : '/qa')
    if (failure) clearQaDraft()
  } catch { clearQaDraft() }
}
async function createWeakTask(topic: string) {
  const sourceId = submission.value?.submission_id
  if (!sourceId) return
  taskSaving.value = topic
  try {
    await learningApi.createTask({
      title: `复习：${topic}`,
      source_type: 'exam',
      source_id: sourceId,
      knowledge_tag: topic,
      course_id: review.value?.course_id || undefined,
    })
    taskCreated.value = new Set(taskCreated.value).add(topic)
  } catch { errorMessage.value = '学习任务保存失败，请稍后重试。' }
  finally { taskSaving.value = '' }
}
function restart() {
  stopPoll()
  const current = ++generation
  loading.value = true
  submission.value = null
  errorMessage.value = ''
  filter.value = 'all'
  openQuestion.value = ''
  void poll(current, String(route.params.submissionId))
}
watch(() => route.params.submissionId, restart, { immediate: true })
onUnmounted(() => { active = false; generation++; stopPoll() })
</script>

<style scoped>
.exam-result { max-width: 1000px; margin: 0 auto; }
.result-header { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 16px; }
.result-header h1 { margin: 0; font-size: clamp(23px, 4vw, 30px); }
.result-link { display: inline-flex; align-items: center; min-height: 44px; padding: 0 8px; border: 0; border-radius: 8px; background: transparent; color: var(--edu-accent); cursor: pointer; font-size: 14px; font-weight: 650; text-decoration: underline; text-underline-offset: 3px; }
.result-link:hover { background: var(--edu-soft); }
.error-state { margin: 24px 0; padding: 24px; background: white; border-radius: 16px; }
.error-state .el-button { min-height: 44px; }
.loading-state { margin-top: 24px; }
.overview-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-bottom: 16px; }
.score-card, .weak-card { min-width: 0; padding: clamp(12px, 3vw, 20px); border: 1px solid var(--edu-border); border-radius: 16px; }
.score-card { background: linear-gradient(145deg, #f0f5ff, #fff); }
.weak-card { background: #f5fbf9; border-color: #d8ebe5; }
.score-card h2, .weak-card h2, .details-heading { margin: 0 0 8px; font-size: 17px; }
.details-heading { margin: 0; }
.score-num { font-size: 40px; line-height:1.2; font-weight: 700; color: #345cde; }
.score-full { font-size: 18px; color: var(--edu-muted); }
.score-stats { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 14px 0 0; }
.score-stats div { padding: 8px; border-radius: 8px; background: var(--edu-surface); }
.score-stats dt, .weak-list small { color: var(--edu-muted); font-size: 13px; }
.score-stats dd { margin: 2px 0 0; font-size: 16px; font-weight: 700; }
.weak-list { list-style: none; margin: 0; padding: 0; }
.weak-list li { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 6px 0; border-bottom: 1px solid #d8ebe5; }
.weak-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 2px; }
.weak-actions button:disabled { color: var(--edu-muted); cursor: default; }
.weak-list li:last-child { border-bottom: 0; }
.weak-list span { display: grid; gap: 4px; min-width: 0; overflow-wrap: anywhere; }
.weak-list button { flex: none; }
.weak-summary { margin: 8px 0; font-size: 14px; line-height: 1.65; color: var(--edu-muted); overflow-wrap: anywhere; }
.question-filters { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.question-filters button { min-height: 44px; padding: 5px 10px; border: 1px solid #aab9d3; border-radius: 10px; background: var(--edu-surface); color: var(--edu-muted); cursor: pointer; font-size: 14px; }
.question-filters button[aria-pressed=true] { border-color: var(--edu-accent); color: var(--edu-accent); background: var(--edu-soft); font-weight: 700; }
.exam-result :deep(.el-collapse-item__header) { min-height: 44px; height: auto; }
.q-title { display: flex; flex-wrap:wrap; align-items: center; gap:4px 8px; min-width:0; padding:8px 0; line-height:1.5; }
.q-score-tag { margin-left: 0; }
.q-detail { display: grid; gap: 12px; padding: 8px 2px 4px; }
.q-block { min-width: 0; padding: 11px 13px; border: 1px solid var(--edu-border); border-radius: 10px; background: #fbfcff; }
.q-answer-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 12px; }
.q-correct { background: #f5fdfa; border-color: #d5ede6; }
.q-label { margin-bottom: 4px; color: var(--edu-muted); font-size: 12.5px; font-weight: 650; letter-spacing: .02em; }
.q-text { white-space: pre-wrap; overflow-wrap: anywhere; color: var(--edu-ink); font-size: 14px; line-height: 1.75; }
.q-missing-note { margin: 0; padding: 10px 13px; border: 1px dashed #cbd6e8; border-radius: 10px; color: var(--edu-muted); font-size: 13.5px; line-height: 1.65; background: #f8faff; }
.teacher-comment { color: #743f00; background: #fff7e6; border-color: #f2dcb5; }
.teacher-comment .q-label { color: #875000; }
.teacher-comment .q-text { color: #743f00; }
.q-final { color: var(--edu-muted); font-size: 13.5px; line-height: 1.6; }
.q-final b { color: var(--edu-accent); font-size: 16px; }
@media (max-width: 640px) { .overview-grid { grid-template-columns: minmax(0, 1fr); } .score-num { font-size: 34px; } .q-title { font-size: 14px; } }
</style>
