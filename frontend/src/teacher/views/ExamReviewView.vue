<template>
  <div class="exam-review-page">
    <header class="page-intro">
      <span class="intro-icon" aria-hidden="true"><img src="@/assets/tool-exam.svg" alt="" /></span>
      <div>
        <h1>分享试卷与发布成绩</h1>
        <p>选择已发布的试卷生成学生提交链接，并复核 AI 预批改后的答卷，确认或改分后发布成绩。</p>
      </div>
    </header>

    <nav class="review-tabs" aria-label="试卷工作区">
      <RouterLink :to="{ query: reviewQuery }" :aria-current="!isShare ? 'page' : undefined">待复核答卷</RouterLink>
      <RouterLink :to="{ query: shareQuery }" :aria-current="isShare ? 'page' : undefined">分享试卷</RouterLink>
    </nav>
    <el-card v-if="isShare" class="share-card" shadow="never">
      <template #header>
        <div class="card-heading">
          <div>
            <h2 ref="shareHeading" class="section-heading" tabindex="-1">分享试卷</h2>
            <p>选择一份已发布的试卷，生成学生答卷提交链接。学生打开链接登录后上传 Word 答卷。</p>
          </div>
        </div>
      </template>
      <label for="share-exam" class="field-label">选择试卷</label>
      <select id="share-exam" v-model="shareExamId" class="share-select" :disabled="loadingExams || !shareableExams.length">
        <option value="" disabled>{{ loadingExams ? '正在加载试卷…' : '请选择试卷' }}</option>
        <option v-for="exam in shareableExams" :key="exam.id" :value="exam.id">{{ exam.title }}</option>
      </select>
      <p v-if="loadingExams" class="field-note" role="status">正在加载可分享试卷…</p>
      <p v-else-if="shareError" class="inline-error" role="alert">
        试卷加载失败。
        <button type="button" class="inline-action" @click="loadShareableExams">重试</button>
      </p>
      <p v-else-if="!shareableExams.length" class="empty-note">暂无开放的试卷。</p>
      <p v-if="shareExamId && !shareUrl" id="share-origin-help" class="share-local-warning" role="status">
        公开分享地址不可用。请管理员配置公开站点地址（VITE_PUBLIC_SITE_URL），并确认接口地址可供学生访问。
      </p>
      <div v-if="shareExamId" class="share-controls">
        <div v-if="shareUrl" class="share-link-field">
          <label for="share-link" class="field-label">学生答卷提交链接</label>
          <input id="share-link" ref="shareInput" :value="shareUrl" readonly @focus="shareInput?.select()" />
        </div>
        <div class="share-buttons">
          <el-button type="primary" class="copy-button" :disabled="!shareUrl" :aria-describedby="!shareUrl ? 'share-origin-help' : undefined" @click="copyShareUrl('link')">{{ copied === 'link' ? '已复制' : '复制链接' }}</el-button>
          <el-button class="copy-button" :disabled="!shareUrl" :aria-describedby="!shareUrl ? 'share-origin-help' : undefined" @click="copyShareUrl('instructions')">{{ copied === 'instructions' ? '已复制' : '复制分享说明' }}</el-button>
        </div>
      </div>
      <p v-if="shareUrl" class="field-note">复制后发给学生。复制不可用时，可从输入框手动选择链接。</p>
      <span class="sr-status" role="status">{{ copied === 'instructions' ? '分享说明已复制' : copied === 'link' ? '答卷提交链接已复制' : '' }}</span>
    </el-card>
    <el-card v-else class="review-card" shadow="never">
      <template #header>
        <div class="card-heading card-heading-row">
          <div>
            <h2 ref="reviewHeading" class="section-heading" tabindex="-1">待复核答卷</h2>
            <p>学生提交并完成 AI 预批改后进入这里；复核确认或改分发布后，学生才能查看成绩。</p>
          </div>
          <el-button :icon="Refresh" circle size="default" class="refresh-circle" :loading="loading" aria-label="刷新待复核列表" title="刷新待复核列表" @click="fetchList" />
        </div>
      </template>

      <p v-if="listError" class="inline-error" role="alert">
        待复核列表加载失败。
        <button type="button" class="inline-action" @click="fetchList">重试</button>
      </p>
      <div v-if="!listError && !loading && !list.length" class="review-empty" role="status">
        <strong>暂无待复核答卷</strong>
        <p>学生提交答卷并完成 AI 预批改后，会出现在这里。</p>
        <div class="review-empty-actions">
          <el-button type="primary" @click="router.push({ query: shareQuery })">查看分享设置</el-button>
          <el-button @click="fetchList">重新检查</el-button>
          <RouterLink class="edu-link-pill" to="/teacher/classes">查看班级提交情况</RouterLink>
        </div>
      </div>
      <el-table v-if="!listError && (loading || list.length)" class="desktop-review-list" :data="list" v-loading="loading" size="default" empty-text="暂无待复核答卷">
        <el-table-column prop="student_name" label="学员" width="100" />
        <el-table-column prop="exam_title" label="试卷" />
        <el-table-column label="提交时间" width="156">
          <template #default="{ row }">
            <time :datetime="row.submitted_at || undefined">{{ formatDateTime(row.submitted_at) }}</time>
          </template>
        </el-table-column>
        <el-table-column label="AI 预评分" width="120">
          <template #default="{ row }">
            <span v-if="row.requires_resubmission">无法复核</span>
            <template v-else>{{ row.pre_review?.total_score }} / {{ row.pre_review?.full_score }}</template>
          </template>
        </el-table-column>
        <el-table-column label="待确认题数" width="100">
          <template #default="{ row }">
            <el-tag v-if="!row.requires_resubmission" type="warning" size="small">{{ row.pre_review?.needs_review_count }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button v-if="row.requires_resubmission" type="warning" text size="small" :disabled="confirming" @click="returnSubmission(row.submission_id)">退回重交</el-button>
            <el-button v-else type="primary" text size="small" @click="openReview(row.submission_id)">
              审阅
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!listError && (loading || list.length)" class="mobile-review-list" v-loading="loading">
        <article v-for="item in list" :key="item.submission_id" class="mobile-review-item">
          <strong>{{ item.student_name }}</strong><p>{{ item.exam_title }}</p>
          <p v-if="item.requires_resubmission">无法复核</p>
          <p v-else>AI 预评分：{{ item.pre_review?.total_score ?? '暂无' }} / {{ item.pre_review?.full_score ?? '暂无' }} · 待确认 {{ item.pre_review?.needs_review_count ?? '未知' }} 题</p>
          <el-button v-if="item.requires_resubmission" type="warning" text :disabled="confirming" @click="returnSubmission(item.submission_id)">退回重交</el-button>
          <el-button v-else type="primary" text @click="openReview(item.submission_id)">审阅</el-button>
        </article>
      </div>
    </el-card>

    <!-- 审阅抽屉 -->
    <el-drawer v-model="drawerVisible" class="teacher-review-drawer" title="复核答卷" :size="drawerSize" direction="rtl" destroy-on-close :before-close="closeReview">
      <div v-if="currentReview" class="review-drawer">
        <div class="review-scroll">

        <div v-if="currentMeta" class="review-context">
          <span>学员：<strong>{{ currentMeta.student_name }}</strong></span>
          <span>试卷：<strong>{{ currentMeta.exam_title }}</strong></span>
          <time :datetime="currentMeta.submitted_at || undefined">提交时间：{{ formatDateTime(currentMeta.submitted_at) }}</time>
        </div>

        <!-- 汇总信息 -->
        <div class="review-stats">
          <div class="review-stat">
            <span class="review-stat-label">AI 预评分</span>
            <strong>{{ currentReview.pre_review_summary?.total_score }} / {{ currentReview.pre_review_summary?.full_score }} 分</strong>
          </div>
          <div class="review-stat">
            <span class="review-stat-label">待确认题数</span>
            <strong><el-tag type="warning" size="small">{{ pendingReviewCount }} 题</el-tag></strong>
          </div>
          <div class="review-stat review-stat-wide">
            <span class="review-stat-label">知识薄弱点</span>
            <div class="weak-list">
              <span v-if="!currentReview.weak_points?.length" class="weak-empty">暂无</span>
              <el-tag
                v-for="wp in currentReview.weak_points?.slice(0, 3)"
                :key="wp.tag"
                type="danger"
                size="small"
              >
                {{ wp.tag }}
              </el-tag>
            </div>
          </div>
        </div>

        <!-- 逐题列表 -->
        <div class="question-workspace">
        <nav class="question-nav" aria-label="题号定位">
          <button v-for="{ q, index } in questionNavigation" :key="q.question_id" type="button"
            :class="{ 'pending-question': q.needs_review }" @click="goToQuestion(q.question_id, index)">
            第 {{ q.question_no }} 题 · {{ scoreChanged(q) ? '已改分' : (q.needs_review ? '待确认' : '已预评') }}
          </button>
        </nav>
        <el-collapse v-model="expandedKeys">
          <el-collapse-item
            v-for="{ q, index } in questionNavigation"
            :key="q.question_id"
            :name="q.question_id"
            :id="`review-question-${index}`"
          >
            <template #title>
              <div class="q-title-row">
                <span class="q-no">第 {{ q.question_no }} 题</span>
                <el-tag :type="typeTagType(q.question_type)" size="small" style="margin-left: 6px">
                  {{ questionTypeLabel(q.question_type) }}
                </el-tag>
                <el-tag
                  :type="scoreChanged(q) ? 'danger' : (q.needs_review ? 'warning' : 'success')"
                  size="small"
                  style="margin-left: 6px"
                >
                  {{ scoreChanged(q) ? '已改分 ' + modifications[q.question_id]?.new_score : (q.requires_manual_score ? '待人工评分' : q.score) }}
                  / {{ q.full_score }} 分
                  <span v-if="q.needs_review && !scoreChanged(q)">· 需确认</span>
                </el-tag>
              </div>
            </template>

            <div class="q-detail">
              <!-- 题目内容 -->
              <div v-if="q.content" class="q-section">
                <div class="q-label">题目</div>
                <div class="q-content">{{ q.content }}</div>
              </div>

              <!-- 学员答案 & 参考答案 -->
              <div class="q-row">
                <div class="q-col">
                  <div class="q-label">学员答案</div>
                  <div class="q-answer">{{ q.student_answer || '（未作答）' }}</div>
                </div>
                <div v-if="q.correct_answer" class="q-col">
                  <div class="q-label">参考答案</div>
                  <div class="q-answer correct">{{ q.correct_answer }}</div>
                </div>
              </div>

              <!-- AI 反馈 -->
              <div class="q-section">
                <div class="q-label">AI 批改反馈</div>
                <div class="q-feedback">{{ q.ai_feedback }}</div>
              </div>

              <!-- 得分点（简答题） -->
              <div v-if="q.point_results?.length" class="q-section">
                <div class="q-label">得分点明细</div>
                <div v-for="(pt, i) in q.point_results" :key="i" class="point-row">
                  <el-icon :color="pt.earned ? '#67c23a' : '#f56c6c'">
                    <component :is="pt.earned ? CircleCheck : CircleClose" />
                  </el-icon>
                  <span style="margin-left: 4px">{{ pt.point_desc }}（{{ pt.point_score }}分）</span>
                  <span v-if="!pt.earned && pt.missing" style="color:#f56c6c; margin-left: 4px">— {{ pt.missing }}</span>
                </div>
              </div>

              <!-- 代码题：测试用例 -->
              <div v-if="q.question_type === 'code'" class="q-section">
                <div class="q-label">测试用例</div>
                <span v-if="q.sandbox_skipped" class="muted-copy">未执行自动测试</span>
                <span v-else>通过 {{ q.test_cases_passed }} / {{ q.test_cases_total }}</span>
              </div>

              <!-- 教师改分区 -->
              <div class="q-modify-row">
                <span class="q-label score-comparison">分数对照
                  <strong>{{ q.requires_manual_score ? '待人工评分' : q.score ?? '暂无' }} → {{ modifications[q.question_id].new_score || '待填写' }}</strong>
                </span>
                <el-input
                  v-model="modifications[q.question_id].new_score"
                  inputmode="decimal"
                  :aria-label="`第 ${q.question_no} 题评分`"
                  :class="{ 'score-invalid': Boolean(scoreInputError(q)) }" :aria-invalid="!!scoreInputError(q)"
                  :aria-describedby="scoreInputError(q) ? `score-error-${q.question_id}` : undefined"
                  size="small"
                  style="width: 110px"
                />
                <span style="font-size:12px; color:#909399; margin: 0 4px">/ {{ q.full_score }}</span>
                <span v-if="scoreInputError(q)" :id="`score-error-${q.question_id}`" class="score-inline-error" role="alert">{{ scoreInputError(q) }}</span>
                <el-input
                  v-model="modifications[q.question_id].comment"
                  placeholder="教师批注（可选）"
                  :aria-label="`第 ${q.question_no} 题教师批注`"
                  size="small"
                  style="flex: 1; min-width: 180px; max-width: 320px"
                />
              </div>
            </div>
          </el-collapse-item>
        </el-collapse>
        </div>
        </div>

        <!-- 操作栏 -->
        <div class="action-bar">
          <div class="action-buttons">
            <el-button :disabled="activeQuestionIndex <= 0" @click="goToPreviousQuestion">上一题</el-button>
            <el-button v-if="pendingReviewCount" @click="goToNextPending">下一待确认题</el-button>
          </div>
          <div class="action-copy">
            <span v-if="noReadableAnswers" role="alert">未识别到有效作答。退回后，学生可以重新提交答卷。</span>
            <button v-else-if="invalidScore" type="button" class="inline-action" @click="focusInvalidScore">请检查第 {{ invalidScore.q.question_no }} 题评分</button>
            <span v-else-if="!hasEdits">AI 预批改结果未修改；确认后将直接发布成绩，学生可查看最终得分。</span>
            <span v-else>已修改 <b>{{ changedCount }}</b> 题；确认后将发布改分与批注，学生可查看最终成绩。</span>
          </div>
          <div class="action-buttons">
            <el-button @click="closeReview(() => drawerVisible = false)" :disabled="confirming">取消</el-button>
            <el-button v-if="noReadableAnswers && currentMeta" type="warning" :loading="confirming" @click="returnSubmission(currentMeta.submission_id)">退回重交</el-button>
            <el-button v-else type="primary" :loading="confirming" :disabled="noReadableAnswers || !!invalidScore || !questionNavigation.length" @click="confirmReview">
              {{ hasEdits ? '修改后确认发布' : '确认发布' }}
            </el-button>
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, onUnmounted, nextTick, h, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, ElTable, ElTableColumn } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import { CircleCheck, CircleClose, Refresh } from '@element-plus/icons-vue'
import { examApi, type PendingReviewItem } from '@/teacher/api/exam'
import type { ReviewDetail, ShareableExam } from '@/api/exam'
import { formatDateTime } from '@/utils/format'
import { questionTypeLabel } from '@/utils/questionType'
import { publicSiteLink } from '@/utils/url'

const router = useRouter()
const route = useRoute()
const drawerSize = ref(window.innerWidth < 768 ? '100%' : 'min(1100px, 88vw)')
function updateDrawerSize() { drawerSize.value = window.innerWidth < 768 ? '100%' : 'min(1100px, 88vw)' }
onMounted(() => window.addEventListener('resize', updateDrawerSize))
onUnmounted(() => window.removeEventListener('resize', updateDrawerSize))
const isShare = computed(() => route.query.share === '1' && !route.query.submission_id)
const reviewQuery = computed(() => {
  const query = { ...route.query }
  delete query.share
  return query
})
const shareQuery = computed(() => {
  const query = { ...route.query }
  delete query.submission_id
  return { ...query, share: '1' }
})
const copied = ref<'link' | 'instructions' | null>(null)
let copyTimer: number | undefined
function clearCopyStatus() {
  window.clearTimeout(copyTimer)
  copied.value = null
}
onUnmounted(clearCopyStatus)
const shareableExams = ref<ShareableExam[]>([])
const shareExamId = ref('')
watch(shareExamId, clearCopyStatus)
const shareInput = ref<HTMLInputElement>()
const shareHeading = ref<HTMLElement>()
const reviewHeading = ref<HTMLElement>()
const loadingExams = ref(false)
const shareError = ref(false)
const shareUrl = computed(() => {
  if (!shareExamId.value) return ''
  const { href } = router.resolve({ name: 'exam', query: { exam_id: shareExamId.value } })
  return publicSiteLink(href)
})

async function loadShareableExams() {
  if (loadingExams.value) return
  loadingExams.value = true
  shareError.value = false
  try {
    const { data } = await examApi.listShareableExams()
    shareableExams.value = data.items
  } catch {
    shareError.value = true
  } finally {
    loadingExams.value = false
  }
}

async function copyShareUrl(kind: 'link' | 'instructions') {
  const url = shareUrl.value
  if (!url) return
  const content = kind === 'instructions' ? `请打开以下链接，登录后上传 Word 答卷：
${url}` : url
  try {
    await navigator.clipboard.writeText(content)
    if (shareUrl.value !== url || !isShare.value) return
    clearCopyStatus()
    copied.value = kind
    copyTimer = window.setTimeout(clearCopyStatus, 2200)
  } catch {
    if (kind === 'instructions') {
      await ElMessageBox.alert(h('textarea', {
        readonly: true, value: content, 'aria-label': '分享说明',
        style: { width: '100%', minHeight: '96px' },
        onFocus: (event: FocusEvent) => (event.target as HTMLTextAreaElement).select(),
      }), '手动复制分享说明').catch(() => {})
      return
    }
    shareInput.value?.focus()
    shareInput.value?.select()
    ElMessage.info('已选中链接，请手动复制')
  }
}

const loading = ref(false)
const listError = ref(false)
const list = ref<PendingReviewItem[]>([])
const drawerVisible = ref(false)
const currentReview = ref<ReviewDetail | null>(null)
const confirming = ref(false)
const expandedKeys = ref<string[]>([])
const currentMeta = computed(() => {
  const id = currentReview.value?.submission_id
  return id === undefined ? undefined : list.value.find(item => String(item.submission_id) === String(id))
})
const pendingReviewCount = computed(() => currentReview.value?.pre_review_summary?.by_question?.filter(q => q.needs_review).length ?? 0)

function prefersReducedMotion() {
  return typeof window !== 'undefined' && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}
function focusHeading(heading: HTMLElement | undefined) {
  if (!heading) return
  heading.scrollIntoView({ block: 'start', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
  heading.focus({ preventScroll: true })
}
watch(isShare, async (sharing) => {
  clearCopyStatus()
  await nextTick()
  focusHeading(sharing ? shareHeading.value : reviewHeading.value)
})
watch(() => route.query.submission_id, async (id) => {
  if (typeof id !== 'string' || !id) return
  if (drawerVisible.value && (confirming.value || !await mayDiscard())) {
    await router.replace({ query: { ...route.query, submission_id: undefined } })
    return
  }
  void fetchList()
})

const activeQuestionIndex = ref(-1)
const questionNavigation = computed(() => {
  const questions = currentReview.value?.pre_review_summary.by_question ?? []
  const entries = questions.map((q, index) => ({ q, index }))
  return [...entries.filter(({ q }) => q.needs_review), ...entries.filter(({ q }) => !q.needs_review)]
})
async function goToPreviousQuestion() {
  const nav = questionNavigation.value
  const currentPos = nav.findIndex(entry => entry.index === activeQuestionIndex.value)
  const previous = currentPos > 0 ? nav[currentPos - 1] : undefined
  if (previous) await goToQuestion(previous.q.question_id, previous.index)
}
async function goToNextPending() {
  const pending = questionNavigation.value.filter(({ q }) => q.needs_review)
  const next = pending.find(entry => entry.index > activeQuestionIndex.value) ?? pending[0]
  if (next) await goToQuestion(next.q.question_id, next.index)
}

// 每题：{ new_score, comment }，初始化为 AI 分数
const modifications = reactive<Record<string, { new_score: string; comment: string }>>({})

// 计算被修改的题目数（和 AI 分数不同的）
const changedCount = computed(() => {
  if (!currentReview.value) return 0
  return currentReview.value.pre_review_summary.by_question.filter(q => scoreChanged(q) || !!modifications[q.question_id]?.comment.trim()).length
})
const hasEdits = computed(() => changedCount.value > 0)
function scoreInputError(q: ReviewDetail['pre_review_summary']['by_question'][number]) {
  const raw = modifications[q.question_id]?.new_score?.trim() ?? ''
  if (!raw) return '请填写分数'
  const num = Number(raw)
  if (!Number.isFinite(num) || num < 0 || num > q.full_score) {
    return `须在 0–${q.full_score} 之间`
  }
  return ''
}
const hasUnsavedInput = computed(() => currentReview.value?.pre_review_summary.by_question.some(q => {
  const mod = modifications[q.question_id]
  const original = q.requires_manual_score || q.score == null ? '' : String(q.score)
  return mod && (mod.new_score !== original || mod.comment.length > 0)
}) ?? false)
const noReadableAnswers = computed(() => currentReview.value?.pre_review_summary.by_question.every(
  q => !q.student_answer?.trim(),
) ?? false)

async function mayDiscard() {
  if (!hasUnsavedInput.value) return true
  try {
    await ElMessageBox.confirm('当前改分或批注尚未发布，离开将丢失。', '放弃未保存的修改？', { type: 'warning' })
    return true
  } catch { return false }
}
async function closeReview(done: () => void) {
  if (!confirming.value && await mayDiscard()) done()
}
onBeforeRouteLeave(async () => !drawerVisible.value || (!confirming.value && await mayDiscard()))

function warnBeforeUnload(event: BeforeUnloadEvent) {
  if (!drawerVisible.value || !hasUnsavedInput.value) return
  event.preventDefault()
  event.returnValue = ''
}
onMounted(() => window.addEventListener('beforeunload', warnBeforeUnload))
onUnmounted(() => window.removeEventListener('beforeunload', warnBeforeUnload))

function scoreChanged(q: ReviewDetail['pre_review_summary']['by_question'][number]) {
  const mod = modifications[q.question_id]
  return !!mod?.new_score.trim() && Number(mod.new_score) !== (q.requires_manual_score ? undefined : q.score)
}

function typeTagType(type: string) {
  const map: Record<string, string> = {
    single_choice: '',
    multi_choice:  '',
    judge:         '',
    short_answer:  'warning',
    code:          'danger',
  }
  return (map[type] ?? '') as '' | 'success' | 'warning' | 'danger' | 'info'
}

async function fetchList() {
  if (loading.value) return
  loading.value = true
  listError.value = false
  try {
    const { data } = await examApi.getPendingReviews()
    list.value = data.items
    const id = typeof route.query.submission_id === 'string' ? route.query.submission_id : ''
    if (id) {
      const requested = list.value.find(item => String(item.submission_id) === id)
      if (requested?.requires_resubmission) {
        ElMessage.warning('该答卷无法复核，可在列表中退回重交。')
        const query = { ...route.query }; delete query.submission_id; delete query.share; await router.replace({ query })
      } else if (requested) {
        if (await openReview(id)) { const query = { ...route.query }; delete query.submission_id; delete query.share; await router.replace({ query }) }
      } else {
        ElMessage.info('该答卷已处理或不在当前待复核列表中')
        const query = { ...route.query }; delete query.submission_id; await router.replace({ query })
      }
    }
  } catch {
    listError.value = true
  } finally {
    loading.value = false
  }
}

async function returnSubmission(submissionId: string) {
  const item = list.value.find(row => row.submission_id === submissionId)
  if (!item || confirming.value) return
  confirming.value = true
  try {
    try {
      await ElMessageBox.confirm('学生可重新上传这份答卷。请确认退回。', '退回答卷', {
        type: 'warning', confirmButtonText: '确认退回', cancelButtonText: '取消',
      })
    } catch { return }
    await examApi.returnForResubmission(item.submission_id, item.submitted_at || null)
    if (currentReview.value?.submission_id === item.submission_id) drawerVisible.value = false
    ElMessage.success('答卷已退回，学生可重新提交。')
    await fetchList()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail ?? '退回答卷失败，请刷新后重试')
    await fetchList()
  } finally {
    confirming.value = false
  }
}

async function openReview(submissionId: string) {
  try {
    const { data } = await examApi.getSubmissionReviewTeacher(submissionId)
    currentReview.value = data

    const questions = data.pre_review_summary?.by_question ?? []
    for (const q of questions) {
      modifications[q.question_id] = { new_score: q.requires_manual_score || q.score == null ? '' : String(q.score), comment: '' }
    }
    activeQuestionIndex.value = -1
    expandedKeys.value = questions.filter(q => q.needs_review).map(q => q.question_id)
    drawerVisible.value = true
    return true
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail ?? '无法打开复核详情，请重试')
    return false
  }
}
async function goToQuestion(id: string, index: number) {
  if (!expandedKeys.value.includes(id)) expandedKeys.value.push(id)
  await nextTick()
  activeQuestionIndex.value = index
  const question = document.getElementById(`review-question-${index}`)
  question?.scrollIntoView({ block: 'start' })
  question?.querySelector<HTMLElement>('.el-collapse-item__header')?.focus({ preventScroll: true })
}

const invalidScore = computed(() => questionNavigation.value.find(({ q }) => scoreInputError(q)))
async function focusInvalidScore() {
  const entry = invalidScore.value
  if (!entry) return
  await goToQuestion(entry.q.question_id, entry.index)
  document.getElementById('review-question-' + entry.index)?.querySelector<HTMLInputElement>('input[aria-invalid=true]')?.focus()
}

async function confirmReview() {
  if (!currentReview.value || confirming.value || noReadableAnswers.value) return
  confirming.value = true
  try {
    const questions = currentReview.value.pre_review_summary.by_question ?? []

    if (!questions.length || invalidScore.value) {
      await focusInvalidScore()
      return
    }
    const changedMods = questions
      .filter(q => scoreChanged(q) || modifications[q.question_id].comment.trim())
      .map(q => ({
        question_id: q.question_id,
        new_score:   scoreChanged(q) ? Number(modifications[q.question_id].new_score) : undefined,
        comment:     modifications[q.question_id].comment || undefined,
      }))

    const action = changedMods.length > 0 ? 'modify' : 'approve'

    try {
      const details = questions.filter(q => scoreChanged(q) || modifications[q.question_id].comment.trim()).map(q => {
        const mod = modifications[q.question_id]
        const parts = [scoreChanged(q) ? `分数：${q.requires_manual_score ? '待人工评分' : q.score} → ${mod.new_score}` : '', mod.comment.trim() ? `批注：${mod.comment.trim()}` : ''].filter(Boolean)
        return h('li', { style: 'white-space: pre-wrap; overflow-wrap: anywhere' }, `第 ${q.question_no} 题：${parts.join('；')}`)
      })
      await ElMessageBox.confirm(h('div', [h('p', '确认发布该答卷成绩？'), details.length ? h('ul', details) : h('p', '未修改分数或批注。')]), '确认发布成绩', { type: 'warning', confirmButtonText: '确认发布', cancelButtonText: '返回检查' })
    } catch { return }

    await examApi.confirmReview(currentReview.value.submission_id, {
      action,
      modifications: changedMods,
    })

    ElMessage.success('批改结果已发布')
    drawerVisible.value = false
    fetchList()
  } catch (e: any) {
    if (e?.response?.status === 409) {
      drawerVisible.value = false
      currentReview.value = null
      if (!e.response.data?.detail) ElMessage.warning('答卷状态已变化，请在刷新后的列表中重新查看。')
      await fetchList()
    } else ElMessage.error(e?.response?.data?.detail ?? '发布失败，请重试')
  } finally {
    confirming.value = false
  }
}

onMounted(() => {
  void fetchList()
  void loadShareableExams()
  if (isShare.value) void nextTick(() => focusHeading(shareHeading.value))
})
</script>

<style scoped>
.exam-review-page { max-width: 1200px; margin: 0 auto; }
.page-intro { margin: 3px 0 24px; display: flex; align-items: center; gap: 16px; }
.intro-icon { flex: none; display: grid; place-items: center; width: 72px; height: 72px; border-radius: 18px; background: #fff4e1; }
.intro-icon img { width: 60px; height: 60px; object-fit: contain; }
.page-intro h1 { margin: 0; font-size: clamp(27px, 4vw, 36px); line-height: 1.2; }
.page-intro p { margin: 8px 0 0; color: var(--edu-muted); line-height: 1.6; }
.share-card, .review-card { margin-bottom: 16px; }
.share-card { border: 1px solid #dce6fa; }
.review-tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
.review-tabs a { display: inline-flex; min-height: 44px; align-items: center; padding: 0 14px; border-radius: 10px; color: #12254b; background: #edf2ff; text-decoration: none; }
.review-tabs a[aria-current] { color: white; background: #087a79; font-weight: 650; }
.sr-status { position: absolute; width: 1px; height: 1px; clip-path: inset(50%); overflow: hidden; }
.card-heading h2 { margin: 0; font-size: 18px; line-height: 1.4; }
.card-heading p { margin: 6px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.6; }
.card-heading-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.section-heading { border-radius: 4px; }
.section-heading:focus { outline: none; }
.refresh-circle { width: 40px; height: 40px; min-width: 40px; min-height: 40px; padding: 0; flex: none; aspect-ratio: 1; }
.score-invalid :deep(.el-input__wrapper) { box-shadow: 0 0 0 1px var(--edu-danger) inset; }
.score-inline-error { color: var(--edu-danger); font-size: 12px; font-weight: 600; }
.share-card label { display: block; margin-bottom: 6px; font-weight: 600; }
.share-card select {
  padding: 0 12px;
  line-height: 42px;
  background-color: var(--edu-surface);
}
.share-controls input {
  min-width: 0;
  width: 100%;
  min-height: 44px;
  box-sizing: border-box;
  padding: 9px 11px;
  border: 1px solid var(--edu-border);
  border-radius: 8px;
  background: var(--edu-surface);
  color: var(--edu-ink);
}
.field-label { margin: 0 0 6px; font-weight: 600; font-size: 14px; }
.field-note { margin: 8px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.6; }
.inline-error { margin: 8px 0 0; color: #8d2e1f; font-size: 14px; line-height: 1.7; }
.inline-action { min-height: 44px; padding: 0 12px; border: 1px solid var(--edu-accent); border-radius: 8px; background: #fff; color: var(--edu-accent); font-weight: 600; cursor: pointer; }
.inline-action:hover { background: var(--edu-soft); }
.empty-note { margin: 8px 0 0; padding: 10px 12px; border-radius: 10px; background: var(--edu-soft); color: var(--edu-muted); font-size: 13px; line-height: 1.65; }
.review-empty { margin: 4px 0 12px; padding: clamp(20px, 5vw, 34px); border: 1px dashed var(--edu-border); border-radius: 14px; background: #fbfcff; text-align: center; }
.review-empty strong { display: block; color: var(--edu-ink); font-size: 17px; }
.review-empty p { margin: 8px 0 16px; color: var(--edu-muted); line-height: 1.65; }
.review-empty-actions { display: flex; justify-content: center; flex-wrap: wrap; gap: 8px; }
.review-empty-actions .el-button { min-height: 44px; margin-left: 0; }
.share-controls { display: flex; gap: 10px; margin-top: 14px; align-items: flex-end; }
.share-link-field { flex: 1; min-width: 0; }
.share-link-field .field-label { display: block; }
.share-controls input { width: 100%; }
.share-controls .el-button { flex-shrink: 0; min-height: 44px; }
.share-buttons { display: flex; flex-wrap: wrap; gap: 8px; }
.share-buttons .copy-button { min-width: 96px; margin-left: 0; }
.share-local-warning { margin: 10px 0 0; padding: 8px 10px; border-radius: 8px; background: #fff7e5; color: #7a4b00; font-size: 13px; line-height: 1.65; overflow-wrap: anywhere; }
.list-empty-note { margin: 12px 0 0; padding: 10px 12px; border-radius: 10px; background: var(--edu-soft); color: var(--edu-muted); font-size: 13px; line-height: 1.65; }

.review-context { display: flex; flex-wrap: wrap; gap: 6px 18px; margin-bottom: 14px; color: var(--edu-muted); font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.review-context strong { color: var(--edu-ink); font-weight: 650; }
.review-stats { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 16px; }
.review-stat { display: flex; flex-direction: column; gap: 6px; padding: 10px 12px; border: 1px solid var(--edu-border); border-radius: 10px; background: #f8faff; min-width: 0; }
.review-stat-wide { grid-column: 1 / -1; }
.review-stat-label { color: var(--edu-muted); font-size: 12px; font-weight: 600; }
.review-stat strong { font-size: 15px; overflow-wrap: anywhere; }
.weak-list { display: flex; flex-wrap: wrap; gap: 6px; }
.weak-empty { color: var(--edu-muted); font-size: 13px; }
:global(.teacher-review-drawer .el-drawer__body) { display: flex; flex-direction: column; overflow: hidden; padding: 0; }
.review-drawer { display: flex; flex: 1; flex-direction: column; min-height: 0; }
.review-scroll { flex: 1; min-height: 0; overflow: auto; padding: 0 clamp(12px, 3vw, 28px) 16px; }
.review-scroll :deep(.el-collapse-item__header) { min-height: 44px; height: auto; padding: 8px 0; }

.pending-question { background: #fff4e3 !important; color: #925500 !important; }
.score-comparison { flex-basis: 100%; }
.score-comparison strong { color: #087a79; margin-left: 6px; }
.muted-copy { color: #526580; }

.q-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 0;
}
.q-no { font-weight: 600; }
.question-workspace { display: grid; grid-template-columns: minmax(146px, 0.24fr) minmax(0, 1fr); gap: 16px; }
.question-nav { position: sticky; top: 0; align-self: start; max-height: 45vh; overflow: auto; display: grid; flex-wrap: wrap; gap: 8px; margin: 0; }
.question-nav button { min-height: 44px; padding: 4px 10px; border: 1px solid var(--edu-border); border-radius: 8px; background: white; color: var(--edu-accent); cursor: pointer; }

.q-detail {
  padding: 4px 0 8px 0;
  font-size: 14px;
  line-height: 1.8;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.q-section { display: flex; flex-direction: column; gap: 2px; }

.q-row {
  display: flex;
  gap: 24px;
}
.q-col { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }

.q-label {
  font-size: 12px;
  color: #526580;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.q-content {
  background: #f5f7fa;
  border-radius: 4px;
  padding: 6px 10px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.q-answer {
  background: #f5f7fa;
  border-radius: 4px;
  padding: 6px 10px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  min-height: 32px;
}
.q-answer.correct {
  background: #f0f9eb;
  color: #137360;
}

.q-feedback {
  overflow-wrap: anywhere;
  color: #606266;
  padding: 4px 0;
  white-space: pre-wrap;
}

.point-row {
  flex-wrap: wrap;
  overflow-wrap: anywhere;
  display: flex;
  align-items: center;
  font-size: 13px;
  padding: 2px 0;
}

.q-modify-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 10px;
  background: #fafafa;
  border-radius: 4px;
  border: 1px solid #e4e7ed;
}

.action-bar {
  flex: none;
  background: white;
  padding: 10px clamp(12px, 3vw, 28px) max(12px, env(safe-area-inset-bottom));
  border-top: 1px solid #e4e7ed;
}
.q-modify-row :deep(.el-input__wrapper) { min-height: 44px; }
.action-copy { margin-top: 8px; color: var(--edu-muted); font-size: 13px; line-height: 1.65; }
.action-buttons { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.action-buttons .el-button { min-height: 44px; margin-left: 0; }
.mobile-review-list { display: none; }
.mobile-review-item { padding: 14px 0; border-bottom: 1px solid var(--edu-border); overflow-wrap: anywhere; }
.mobile-review-item p { margin: 8px 0; }
@media (max-width: 900px) {
  .desktop-review-list { display: none; }
  .mobile-review-list { display: block; }
}
@media (max-width: 767px) {
  .mobile-review-item .el-button { min-height: 44px; }
  .page-intro { gap: 12px; }
  .intro-icon { width: 54px; height: 54px; border-radius: 14px; }
  .intro-icon img { width: 48px; height: 48px; }
  .page-intro h1 { font-size: 24px; }
  .page-intro p { font-size: 13px; }
  .review-stats { grid-template-columns: minmax(0, 1fr); }
  .question-workspace { grid-template-columns: minmax(0, 1fr); gap: 8px; }
  .question-nav { position: static; display: flex; max-height: 142px; }
  .q-modify-row { align-items: stretch; }
  .q-modify-row :deep(.el-input) { max-width: 100% !important; }
  .action-bar { padding-bottom: max(16px, env(safe-area-inset-bottom)); }
  .q-row { flex-direction: column; gap: 10px; }
  .q-title-row { flex-wrap: wrap; }
  .share-controls { flex-wrap: wrap; align-items: stretch; }
  .share-link-field { flex-basis: 100%; }
  .share-buttons, .copy-button { width: 100%; }
}
</style>
