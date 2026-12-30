<template>
  <div class="exam-page">
    <header class="page-intro">
      <span class="intro-icon"><img src="@/assets/tool-exam.svg" alt="" /></span>
      <div><h1>答卷与成绩</h1>
      <p>上传你的 Word 答卷。AI 完成预批改后，由教师确认并发布成绩。</p></div>
    </header>

    <ExamPaperPanel :paper-id="sharedExam?.id || resolvedExam?.id" />

    <div class="exam-grid">
      <section class="panel" aria-labelledby="submit-heading">
        <h2 id="submit-heading">提交答卷</h2>
        <p v-if="loadingSharedExam" role="status"><el-skeleton :rows="3" animated /></p>
        <div v-else-if="sharedExamError" role="alert" class="submit-error">
          <p>{{ sharedExamError }}</p>
          <div class="error-actions">
            <el-button v-if="sharedExamErrorKind === 'network'" text type="primary" @click="retrySharedExam">重试加载</el-button>
            <RouterLink :to="{ name: 'exam' }">手动输入试卷 ID</RouterLink>
          </div>
        </div>
        <form v-else novalidate @submit.prevent="handleSubmit">
          <section class="submit-step" aria-labelledby="exam-step-heading">
          <h3 id="exam-step-heading"><span>1</span> 确认试卷</h3>
          <p v-if="sharedExam" class="shared-title">
            已选择试卷 <strong>{{ sharedExam.title }}</strong>
            <RouterLink v-if="!submitting" class="change-exam" :to="{ name: 'exam' }">更换试卷</RouterLink>
          </p>
          <template v-else>
            <label for="exam-id" class="field-label">试卷编号或分享链接</label>
            <input
              id="exam-id" required v-model.trim="examId" type="text" autocomplete="off"
              placeholder="粘贴试卷 ID 或完整分享链接"
              spellcheck="false" :disabled="submitting" :aria-invalid="Boolean(examError)"
              :aria-describedby="examError ? 'exam-id-help exam-id-error' : 'exam-id-help'" @input="onExamInput" @blur="onExamBlur"
            />
            <p id="exam-id-help" class="field-help">粘贴教师提供的试卷 ID 或完整分享链接；填写后会尝试确认试卷名称。</p>
            <p v-if="resolvingExam" class="field-note" role="status">正在确认试卷名称…</p>
            <p v-else-if="resolvedExam && sameExamId(resolvedExam.id, examId)" class="field-note resolved" role="status">
              已确认试卷：<strong>{{ resolvedExam.title }}</strong>
            </p>
            <p v-if="resolveNotice" class="field-error" role="alert">
              {{ resolveNotice }}
              <button type="button" class="inline-retry" @click="retryManualResolve">重试</button>
            </p>
            <p v-if="examError" id="exam-id-error" class="field-error" role="alert">{{ examError }}</p>
          </template>
          </section>
          <div v-if="blockedSubmission" class="field-note" role="status">
            <p>{{ statusLabel(blockedSubmission.status) }}</p>
            <RouterLink :to="resultLink(blockedSubmission.submission_id)">
              {{ blockedSubmission.status === 'published' ? '查看成绩' : '查看答卷进度' }}
            </RouterLink>
            <el-button v-if="blockedSubmission.status !== 'published'" text type="primary" @click="refreshExamStatus">刷新状态</el-button>
          </div>
          <template v-else>
          <section class="submit-step" aria-labelledby="file-step-heading">
            <h3 id="file-step-heading"><span>2</span> 选择答卷</h3>
            <FilePicker v-model="file" v-model:error="fileError" extension=".docx" :max-mib="20"
              :label="file ? '更换 Word 答卷' : '选择 Word 答卷'" :busy="submitting" :progress="progress" />
            <el-button v-if="submitting" @click="transfer?.abort()">{{ progress === 100 ? '取消等待' : '取消上传' }}</el-button>
          </section>
          <section class="submit-step" aria-labelledby="confirm-step-heading">
          <h3 id="confirm-step-heading"><span>3</span> 确认提交</h3>
          <p class="field-help">{{ submitHint }}</p>
          <div v-if="submitError" class="submit-error" role="alert">
            <p>{{ submitError }}</p>
            <RouterLink v-if="existingSubmissionId" :to="resultLink(existingSubmissionId)">查看这份答卷</RouterLink>
          </div>
          <el-button type="primary" native-type="submit" :disabled="!canSubmit" :loading="submitting" class="submit-button">
            {{ submitting ? '正在提交' : submitError ? '重试提交' : '提交答卷' }}
          </el-button>
          </section>
          </template>
        </form>
      </section>

      <section class="panel" aria-labelledby="history-heading" :aria-busy="loadingHistory">
        <div class="panel-heading">
          <h2 id="history-heading">提交记录</h2>
          <el-button text :icon="Refresh" :disabled="loadingHistory" aria-label="刷新提交记录" @click="loadHistory">刷新</el-button>
        </div>
        <p v-if="loadingHistory" class="history-message" role="status"><el-skeleton :rows="3" animated /></p>
        <p v-else-if="historyError" class="history-message" role="alert">暂时无法加载提交记录，请刷新重试。</p>
        <p v-else-if="!history.length" class="history-message">还没有提交记录。上传答卷后，可以在这里跟踪批改进度。</p>
        <ul v-else class="history-list">
          <li v-for="row in history" :key="row.submission_id">
            <RouterLink :to="resultLink(row.submission_id)" class="history-link">
              <span class="history-copy">
                <strong>{{ row.exam_title }}</strong>
                <time :datetime="row.submitted_at || undefined">{{ formatDate(row.submitted_at) }}</time>
              </span>
              <el-tag :type="statusType(row.status)" effect="light">{{ statusLabel(row.status) }}</el-tag>
              <el-icon aria-hidden="true"><ArrowRight /></el-icon>
            </RouterLink>
          </li>
        </ul>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { isAxiosError } from 'axios'
import { ArrowRight, Refresh } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { examApi } from '@/student/api/exam'
import type { MySubmissionItem, ShareableExam } from '@/api/exam'
import FilePicker from '@/components/shared/FilePicker.vue'
import ExamPaperPanel from './ExamPaperPanel.vue'

const router = useRouter()
const route = useRoute()
const sharedExamId = computed(() => {
  const id = route.query.exam_id
  return id === undefined ? null : typeof id === 'string' ? id : ''
})
const sharedExam = ref<ShareableExam | null>(null)
const sharedExamError = ref('')
const sharedExamErrorKind = ref<'' | 'invalid' | 'not_found' | 'network'>('')
const loadingSharedExam = ref(false)
const examId = ref('')
const file = ref<File | null>(null)
const examError = ref('')
const fileError = ref('')
const submitError = ref('')
const duplicate = ref(false)
const duplicateSubmissionId = ref('')
const submitting = ref(false)
const progress = ref<number>()
let transfer: AbortController | undefined
const attempted = ref(false)
const loadingHistory = ref(false)
const historyError = ref(false)
const history = ref<MySubmissionItem[]>([])
const resolvedExam = ref<ShareableExam | null>(null)
const blockedSubmission = computed(() => {
  const submission = (sharedExam.value || resolvedExam.value)?.my_submission
  return submission && submission.status !== 'submitted' ? submission : null
})
const resolvingExam = ref(false)
const resolveNotice = ref('')
const existingSubmissionId = computed(() => duplicate.value
  ? duplicateSubmissionId.value || history.value.find(row => row.exam_id.toLowerCase() === examId.value.toLowerCase())?.submission_id
  : undefined)
const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
const canonicalUuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i
const uuidInText = /[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}/i
const MSG_REQUIRED = '请输入试卷 ID。'
const MSG_FORMAT = '试卷 ID 格式有误，请完整复制教师提供的 ID 或分享链接。'
const MSG_NOT_FOUND = '试卷不存在或已停止接收答卷。'
let sharedRequest = 0
let resolveRequest = 0
let submitRequest = 0
onUnmounted(() => { sharedRequest++; resolveRequest++; submitRequest++; transfer?.abort() })
const canSubmit = computed(() =>
  Boolean((sharedExam.value || canonicalUuid.test(examId.value)) && file.value
    && !blockedSubmission.value && !duplicate.value && !examError.value && !resolvingExam.value && !submitting.value),
)
const submitHint = computed(() => {
  if (submitting.value) return '正在提交答卷，请稍候。'
  if (resolvingExam.value) return '正在确认试卷，请稍候。'
  if (duplicate.value) return '请先检查提交记录。'
  if (examError.value || !canonicalUuid.test(examId.value)) return '请先填写有效的试卷编号或分享链接。'
  if (!file.value) return '请选择 Word 答卷后提交。'
  return '提交后可在结果页查看进度，成绩由教师确认并发布。'
})

/** 从完整分享链接或任意文本中提取试卷 ID，便于学生直接粘贴教师分享的链接。 */
function extractExamId(raw: string): string {
  const text = raw.trim()
  if (!text) return ''
  if (canonicalUuid.test(text)) return text
  try {
    const url = new URL(text)
    const fromQuery = url.searchParams.get('exam_id')
    if (fromQuery !== null) return fromQuery.trim()
  } catch { /* 不是完整 URL，继续按文本提取 */ }
  const match = text.match(uuidInText)
  return match ? match[0] : text
}

function sameExamId(a: string, b: string) {
  return a.toLowerCase() === b.toLowerCase()
}

async function fetchSharedExam(id: string) {
  const request = ++sharedRequest
  loadingSharedExam.value = true
  sharedExamError.value = ''
  sharedExamErrorKind.value = ''
  try {
    const { data } = await examApi.getShareableExam(id)
    if (request !== sharedRequest) return
    sharedExam.value = data
    examId.value = data.id
  } catch (error) {
    if (request !== sharedRequest) return
    sharedExam.value = null
    const status = isAxiosError(error) ? error.response?.status : undefined
    if (status === 403) {
      sharedExamErrorKind.value = 'invalid'
      sharedExamError.value = '没有这份试卷的访问权限，请确认登录账号和班级。'
    } else if (status === 404) {
      sharedExamErrorKind.value = 'not_found'
      sharedExamError.value = MSG_NOT_FOUND
    } else {
      sharedExamErrorKind.value = 'network'
      sharedExamError.value = '暂时无法加载试卷，请重试或手动输入试卷 ID。'
    }
  } finally {
    if (request === sharedRequest) loadingSharedExam.value = false
  }
}

function retrySharedExam() {
  const id = sharedExamId.value
  if (id && canonicalUuid.test(id)) void fetchSharedExam(id)
}

watch(sharedExamId, (id) => {
  sharedRequest++
  resolveRequest++
  submitRequest++
  transfer?.abort()
  submitting.value = false
  sharedExam.value = null
  sharedExamError.value = ''
  sharedExamErrorKind.value = ''
  loadingSharedExam.value = false
  examId.value = ''
  file.value = null
  fileError.value = ''
  examError.value = ''
  submitError.value = ''
  duplicate.value = false
  duplicateSubmissionId.value = ''
  attempted.value = false
  resolvedExam.value = null
  resolvingExam.value = false
  resolveNotice.value = ''

  if (id === null) return
  if (!canonicalUuid.test(id)) {
    sharedExamErrorKind.value = 'invalid'
    sharedExamError.value = '试卷链接格式有误，请向教师索取完整链接。'
    return
  }
  void fetchSharedExam(id)
}, { immediate: true })

function resultLink(submissionId: string) {
  return { name: 'exam-result', params: { submissionId } }
}

async function loadHistory() {
  if (loadingHistory.value) return
  loadingHistory.value = true
  historyError.value = false
  try {
    const { data } = await examApi.listMySubmissions()
    history.value = data.items
  } catch {
    historyError.value = true
  } finally {
    loadingHistory.value = false
  }
}

function validateExamId() {
  if (!examId.value) return MSG_REQUIRED
  if (!canonicalUuid.test(examId.value)) return MSG_FORMAT
  return ''
}

function onExamInput() {
  const raw = examId.value
  const extracted = extractExamId(raw)
  if (extracted !== raw) examId.value = extracted
  resolveRequest++
  resolvingExam.value = false
  resolveNotice.value = ''
  if (resolvedExam.value && !sameExamId(resolvedExam.value.id, examId.value)) resolvedExam.value = null
  submitError.value = ''
  duplicate.value = false
  duplicateSubmissionId.value = ''
  if (attempted.value) {
    // 提交失败后清空内容应立即提示必填；格式错误留到离焦或再次提交时校验，避免输入过程频繁报错
    examError.value = examId.value ? '' : MSG_REQUIRED
  } else if (examError.value && examId.value) {
    examError.value = ''
  }
}

function onExamBlur() {
  if (attempted.value) {
    const message = validateExamId()
    if (message) examError.value = message
    else if (examError.value === MSG_REQUIRED || examError.value === MSG_FORMAT) examError.value = ''
  } else if (examId.value && examError.value !== MSG_NOT_FOUND) {
    // 尚未提交时，仅在失焦且已有输入的情况下校验格式；空值不提前打扰
    examError.value = validateExamId()
  }
  if (!examError.value && !sharedExam.value && canonicalUuid.test(examId.value)) void resolveManualExam()
}

async function resolveManualExam() {
  if (resolvingExam.value) return
  const id = examId.value
  if (!canonicalUuid.test(id)) return
  if (resolvedExam.value && sameExamId(resolvedExam.value.id, id)) return
  const request = ++resolveRequest
  resolvingExam.value = true
  resolveNotice.value = ''
  try {
    const { data } = await examApi.getShareableExam(id)
    if (request !== resolveRequest || !sameExamId(id, examId.value)) return
    resolvedExam.value = data
    if (examError.value === MSG_NOT_FOUND) examError.value = ''
  } catch (error) {
    if (request !== resolveRequest || !sameExamId(id, examId.value)) return
    resolvedExam.value = null
    if (isAxiosError(error) && error.response?.status === 403) {
      examError.value = '没有这份试卷的访问权限，请确认登录账号和班级。'
    } else if (isAxiosError(error) && error.response?.status === 404) {
      examError.value = MSG_NOT_FOUND
    } else {
      resolveNotice.value = '暂时无法确认试卷名称，可直接提交或稍后重试。'
    }
  } finally {
    if (request === resolveRequest) resolvingExam.value = false
  }
}

function retryManualResolve() {
  resolveNotice.value = ''
  void resolveManualExam()
}

function refreshExamStatus() {
  if (sharedExam.value) void fetchSharedExam(sharedExam.value.id)
  else if (!resolvingExam.value) {
    resolvedExam.value = null
    void resolveManualExam()
  }
  void loadHistory()
}

watch(file, () => {
  submitError.value = ''
  duplicate.value = false
  duplicateSubmissionId.value = ''
})

function formatDate(value: string) {
  if (!value) return '提交时间未知'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '提交时间未知' : `提交于 ${dateFormat.format(date)}`
}

function statusType(status: string) {
  if (status === 'published') return 'success'
  if (status === 'pending_review' || status === 'reviewed') return 'warning'
  if (status === 'submitted') return 'danger'
  return 'info'
}

function statusLabel(status: string) {
  if (status === 'published') return '成绩已发布'
  if (status === 'pending_review') return '待教师复核'
  if (status === 'reviewed') return '成绩待发布'
  if (status === 'ai_processing') return 'AI 批改中'
  if (status === 'submitted') return '可重新提交'
  return '状态未知'
}

async function handleSubmit() {
  const selected = file.value
  if (submitting.value) return
  attempted.value = true
  if (!canSubmit.value || !selected) {
    if (!sharedExam.value) examError.value ||= validateExamId()
    if (examError.value) document.getElementById('exam-id')?.focus()
    else if (!selected) fileError.value = '请选择 Word 答卷。'
    return
  }
  submitError.value = ''
  duplicate.value = false
  duplicateSubmissionId.value = ''
  examError.value = sharedExam.value ? '' : validateExamId()
  if (examError.value) return
  const request = ++submitRequest
  submitting.value = true
  progress.value = undefined
  const controller = new AbortController()
  transfer = controller
  try {
    const signature = new Uint8Array(await selected.slice(0, 4).arrayBuffer())
    if (request !== submitRequest) return
    if (signature[0] !== 80 || signature[1] !== 75 || signature[2] !== 3 || signature[3] !== 4) {
      file.value = null
      fileError.value = '无法读取 Word 答卷，请使用 Word 另存为 .docx 后重新选择。'
      return
    }
    const { data } = await examApi.submit(examId.value, selected, {
      signal: controller.signal,
      onUploadProgress: event => {
        if (request === submitRequest && event.progress !== undefined) progress.value = Math.round(100 * event.progress)
      },
    })
    if (request !== submitRequest) return
    ElMessage.success('答卷已提交，可在结果页查看进度。')
    await router.push(resultLink(data.submission_id))
  } catch (error) {
    if (request !== submitRequest) return
    if (controller.signal.aborted) {
      submitError.value = '已取消等待。请先刷新提交记录，确认是否收到答卷后再重试。'
      return
    }
    const response = isAxiosError<{ submission_id?: string; detail?: string }>(error) ? error.response : undefined
    const status = response?.status
    const reason = typeof response?.data?.detail === 'string' ? response.data.detail : ''
    if (status === 403 || (status === 409 && reason.includes('截止'))) {
      duplicate.value = true
      submitError.value = reason || '当前无权提交这份试卷，请联系教师。'
    } else if (status === 409) {
      duplicate.value = true
      submitError.value = '这份试卷已有提交记录，请查看答卷当前状态。'
      const submissionId = response?.data?.submission_id
      if (typeof submissionId === 'string' && canonicalUuid.test(submissionId)) {
        duplicateSubmissionId.value = submissionId
      } else {
        await loadHistory()
      }
    } else if (status === 400 || status === 413 || status === 422) {
      if (reason) { submitError.value = '提交未通过。' + reason; return }
      submitError.value = sharedExam.value
        ? '提交未通过，请检查 Word 答卷，或向教师确认试卷是否仍开放。'
        : '提交未通过，请核对试卷 ID 和 Word 答卷后重试。'
    } else {
      submitError.value = '暂时无法确认提交结果。请先刷新提交记录，再决定是否重试。'
    }
  } finally {
    if (request === submitRequest) { submitting.value = false; transfer = undefined }
  }
}

onMounted(loadHistory)
</script>

<style scoped>
.exam-page { max-width: 1200px; margin: 0 auto; }
.page-intro { margin: 3px 0 24px; display:flex; align-items:center; gap:16px; }
.intro-icon { flex:none; display:grid; place-items:center; width:72px; height:72px; border-radius:18px; background:#fff4e1; }
.intro-icon img { width:60px; height:60px; object-fit:contain; }
.page-intro h1 { margin: 0; font-size: clamp(27px, 4vw, 36px); line-height: 1.2; }
.page-intro p { margin: 8px 0 0; color: var(--edu-muted); line-height: 1.6; }
.exam-grid { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr); gap: 16px; align-items: start; }
.panel { min-width: 0; padding: clamp(18px, 2.5vw, 28px); border: 1px solid #e0e8f7; border-radius: 20px; background: var(--edu-surface); box-shadow:0 8px 24px #345cde0a; }
.panel h2 { margin: 0 0 18px; font-size: 18px; }
.submit-step + .submit-step { margin-top: 16px; padding-top: 12px; border-top: 1px solid var(--edu-border); }
.submit-step h3 { display: flex; align-items: center; gap: 8px; margin: 0 0 10px; font-size: 16px; }
.submit-step h3 span { display: grid; place-items: center; width: 28px; height: 28px; border-radius: 50%; color: var(--edu-accent); background: var(--edu-soft); font-size: 14px; }
.shared-title { margin: 0; padding: 8px 12px; border-radius: 10px; color: var(--edu-success); background: #e4fbf6; line-height: 1.7; overflow-wrap: anywhere; }
.change-exam { display: inline-flex; align-items: center; min-height: 44px; margin-left: 8px; font-size: 13px; color: var(--edu-accent); white-space: nowrap; }
.field-label { display: block; margin: 0 0 6px; font-size: 14px; font-weight: 650; }
#exam-id { width: 100%; min-height: 44px; box-sizing: border-box; padding: 8px 11px; border: 1px solid #a9bad6; border-radius: 10px; color: var(--edu-ink); }
#exam-id:focus-visible { outline: none; border-color: var(--edu-accent); box-shadow: var(--edu-focus-ring); }
#exam-id[aria-invalid=true] { border-color: var(--edu-danger); }
#exam-id[aria-invalid=true]:focus-visible { border-color: var(--edu-danger); box-shadow: 0 0 0 3px rgba(180, 35, 24, .18); }
.field-help { margin: 6px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.55; }
.field-error { margin: 6px 0 0; color: var(--edu-danger); font-size: 13px; line-height: 1.55; }
.field-note { margin: 6px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.55; overflow-wrap: anywhere; }
.field-note.resolved { color: #137360; }
.inline-retry { min-height: 44px; padding: 0 8px; border: 0; background: transparent; color: var(--edu-accent); font-size: 13px; font-weight: 600; text-decoration: underline; cursor: pointer; }
.submit-button { min-height: 44px; min-width:132px; margin-top: 10px; }
.submit-error { margin-top: 12px; padding: 9px 13px; border-radius: 8px; background: #fff3ef; color: #8d2e1f; font-size: 14px; line-height: 1.6; }
.submit-error p { margin: 0; }
.submit-error a { display: inline-flex; align-items: center; min-height: 44px; color: inherit; margin-top: 4px; }
.error-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; margin-top: 4px; }
.error-actions .el-button, .panel-heading .el-button { min-height: 44px; }
.panel-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.panel-heading h2 { margin: 0; }
.history-message { margin: 14px 0 0; color: var(--edu-muted); line-height: 1.6; }
.history-list { padding: 0; margin: 12px 0 0; list-style: none; }
.history-list li + li { border-top: 1px solid var(--edu-border); }
.history-link { display: flex; align-items: center; gap: 8px; padding: 12px 3px; color: var(--edu-ink); text-decoration: none; font-size: 14px; }
.history-link:hover { color: var(--edu-accent); }
.history-copy { display: grid; gap: 4px; flex: 1; min-width: 0; overflow-wrap: anywhere; }
.history-copy time { color: var(--edu-muted); font-size: 12px; }
.history-link > .el-icon, .history-link > .el-tag { flex: none; }
@media (max-width: 980px) {
  .exam-grid { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 600px) { .intro-icon { width:54px; height:54px; border-radius:14px; } .intro-icon img { width:48px; height:48px; } .page-intro { gap:12px; } .page-intro h1 { font-size:24px; } .page-intro p { font-size:13px; } .history-link { flex-wrap:wrap; } .history-copy { min-width:55%; } }
</style>
