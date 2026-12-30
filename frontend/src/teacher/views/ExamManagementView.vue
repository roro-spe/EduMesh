<template>
  <section class="exam-management">
    <header class="management-header">
      <div>
        <h1>试卷管理</h1>
        <p>上传 PDF 自动识别题目，核对题干、分值和参考答案后发布。</p>
      </div>
      <div class="actions">
        <RouterLink class="edu-link-pill" :to="{ path: '/teacher/exam-review', query: { share: '1' } }">分享已有试卷</RouterLink>
        <el-button type="primary" :disabled="busy || loading" @click="create">新建试卷</el-button>
      </div>
    </header>

    <p v-if="error" class="error-banner" role="alert">{{ error }}</p>
    <p v-if="notice" class="notice-banner" role="status">{{ notice }}</p>
    <div class="manager-grid">
      <aside class="panel" aria-label="我的试卷">
        <h2>我的试卷</h2>
        <div v-if="loading" role="status"><el-skeleton :rows="4" animated /></div>
        <p v-else-if="!papers.length" class="muted">还没有试卷。可手动新建，或从 AI 助手保存组卷草稿。</p>
        <ul v-else class="paper-list">
          <li v-for="item in papers" :key="item.id">
            <button type="button" :aria-current="paper?.id === item.id ? 'true' : undefined"
              :disabled="busy" @click="selectPaper(item.id)">
              <strong class="paper-item-title">{{ item.title }}</strong>
              <span class="paper-badge" :class="{ active: item.is_active, stopped: !item.is_active && item.published_once }">{{ item.is_active ? '已发布' : item.published_once ? '已停用' : '草稿' }}</span>
            </button>
          </li>
        </ul>
      </aside>

      <section v-if="!paper" class="panel editor-empty" aria-label="试卷编辑空态">
        <el-empty description="从左侧选择一份试卷查看，或点击右上角「新建试卷」开始出题" />
      </section>
      <section v-else-if="paper && draft" class="panel editor" aria-label="试卷编辑">
        <header class="editor-heading">
          <h2>{{ paper.is_active ? '已发布试卷' : paper.published_once ? '已停用试卷' : '编辑试卷草稿' }}</h2>
          <span>{{ paper.id ? '' : '尚未保存 · ' }}{{ draft.questions.length }} 题 · {{ total }} 分</span>
        </header>
        <div v-if="uploadController" class="upload-transfer">
          <progress :value="uploadProgress" max="100" :aria-label="working" />
          <el-button @click="uploadController.abort()">{{ uploadProgress === 100 || working.includes('识别') ? '取消等待' : '取消上传' }}</el-button>
        </div>
        <fieldset :disabled="busy || paper.is_active || Boolean(paper.published_once)">
          <label>试卷名称 <input ref="titleInput" v-model="draft.title" maxlength="256" required
            :aria-invalid="!draft.title.trim()" :aria-describedby="!draft.title.trim() ? 'paper-title-help' : undefined" /></label>
          <p v-if="!draft.title.trim()" id="paper-title-help" class="field-error">请填写试卷名称</p>
          <label>学生作答说明 <textarea v-model="draft.description" maxlength="3000" rows="2" /></label>
          <div class="pdf-upload-card">
            <div class="pdf-card-head">
              <label for="exam-pdf-input" class="pdf-section-title">试卷卷面 PDF（可选，最多 10 MB）</label>
              <button v-if="paper.paper_filename" type="button" class="pdf-download-btn" @click="downloadPdf(paper.id, paper.paper_filename)">
                <el-icon><Download /></el-icon>
                <span>查看已上传的 {{ paper.paper_filename }}</span>
              </button>
            </div>
            <input id="exam-pdf-input" :key="fileKey" class="sr-file-input" type="file" accept=".pdf,application/pdf" @change="chooseFile" />
            <div class="pdf-dropzone" :class="{ dragging: isDraggingPdf, 'has-file': Boolean(selectedFile || paper.paper_filename) }"
              @dragover.prevent="isDraggingPdf = !busy && !paper.is_active && !paper.published_once"
              @dragleave="isDraggingPdf = false"
              @drop.prevent="onPdfDrop">
              <label v-if="!selectedFile && !paper.paper_filename" for="exam-pdf-input" class="pdf-dropzone-empty">
                <span class="pdf-upload-icon" aria-hidden="true"><el-icon><UploadFilled /></el-icon></span>
                <strong>点击选择或拖放 PDF 卷面</strong>
                <span class="muted">支持自动识别题干、题型与分值，单文件最大 10 MB</span>
              </label>
              <div v-else class="pdf-file-bar">
                <div class="pdf-file-info">
                  <span class="pdf-doc-icon" aria-hidden="true"><el-icon><Document /></el-icon></span>
                  <div class="pdf-file-meta">
                    <strong class="pdf-file-name">{{ selectedFile?.name || paper.paper_filename }}</strong>
                    <span v-if="selectedFile" class="pdf-file-size">{{ formatFileSize(selectedFile.size) }}</span>
                    <span v-else class="pdf-file-size">已上传卷面</span>
                  </div>
                </div>
                <div class="pdf-file-actions">
                  <label v-if="!paper.is_active && !paper.published_once" for="exam-pdf-input" class="pdf-reselect-btn">更换 PDF</label>
                  <el-button v-if="selectedFile" text @click="clearPdfSelection">移除所选 PDF</el-button>
                  <el-button v-if="paper.id && !paper.is_active && (selectedFile || paper.paper_filename)" type="primary" plain @click="recognize(selectedFile)">
                    从 PDF 识别题目
                  </el-button>
                </div>
              </div>
            </div>
            <p v-if="checkingPdf" role="status" class="pdf-status-bar">正在检查 PDF 文件…</p>
            <p v-else-if="!paper.id && selectedFile" role="status" class="pdf-status-bar">首次保存草稿后即可识别 PDF 题目。</p>
            <p v-else-if="working" role="status" class="pdf-status-bar">{{ working }}</p>
            <p v-else-if="recognitionNote" role="status" class="pdf-status-bar">{{ recognitionNote }}</p>
          </div>
          <aside v-if="detected" class="recognition-panel" aria-label="识别结果">
            <p>识别到 {{ detected.questions.length }} 题。已有题目，应用前请核对。</p>
            <div class="recognition-actions">
              <el-button type="primary" @click="replaceWithDetected">使用识别结果</el-button>
              <el-button @click="detected = undefined">保留现有题目</el-button>
            </div>
          </aside>
          <div v-if="!paper.is_active && draft.questions.some(item => item.content.trim())" class="answer-toolbar">
            <div class="answer-copy">
              <strong>参考答案补全</strong>
              <span class="muted">支持本地 Qwen 起草，或导入教师参考答案 JSON 按题干自动匹配</span>
            </div>
            <div class="answer-actions">
              <el-button type="primary" plain :icon="MagicStick" :disabled="!paper.id || !needsAnswers" @click="generateAnswers">用本地 Qwen 补全参考答案</el-button>
              <input id="exam-json-input" class="sr-file-input" type="file" accept=".json,application/json" @change="importAnswers" />
              <label for="exam-json-input" class="json-import-btn">
                <el-icon><Upload /></el-icon>
                <span>导入教师参考答案 JSON</span>
              </label>
            </div>
          </div>
          <details v-if="draft.reference_text">
            <summary>查看 AI 原始草稿</summary>
            <pre>{{ draft.reference_text }}</pre>
          </details>
          <fieldset v-for="(question, index) in draft.questions" :key="index" class="question"
            :aria-describedby="questionErrors[index] && !paper.published_once && !paper.is_active ? 'question-error-' + index : undefined">
            <legend>第 {{ index + 1 }} 题</legend>
            <div class="question-config">
              <label>题型
                <select :value="question.question_type" @change="changeQuestionType(question, ($event.target as HTMLSelectElement).value as QuestionType)">
                  <option v-for="(label, value) in questionTypes" :key="value" :value="value">{{ label }}</option>
                </select>
              </label>
              <label>分值 <input :value="question.score ?? ''" type="number" min="1" max="100"
                placeholder="待确认" @input="setScore(question, $event)" /></label>
              <label>知识点 <input v-model="question.knowledge_tag" maxlength="128" /></label>
              <button v-if="!paper.is_active" type="button" class="remove-question-btn" @click="draft.questions.splice(index, 1)">
                <el-icon><Delete /></el-icon>
                <span>移除此题</span>
              </button>
            </div>
            <PaperQuestionFields :question="question" :number="index + 1" :read-only="paper.is_active || !!paper.published_once" />
            <p v-if="!paper.is_active && !paper.published_once && questionErrors[index]" :id="'question-error-' + index" class="field-error">{{ questionErrors[index] }}</p>
          </fieldset>
          <el-button v-if="!paper.is_active" :icon="Plus" :disabled="draft.questions.length >= 50" @click="addQuestion">添加题目</el-button>
        </fieldset>
        <div v-if="paper.is_active || paper.published_once" class="actions published-actions">
          <RouterLink v-if="paper.class_id" class="edu-link-pill" :to="{ name: 'teacher-classes', query: { class_id: paper.class_id, exam_id: paper.id } }">查看班级学情</RouterLink>
          <span v-if="paper.class_id">{{ paper.course_id ? '所属课程 · ' + (courseTitles[paper.course_id] || courseName(paper.course_id)) : '课程待确认' }}</span>
          <span v-if="paper.due_date">截止时间 · {{ new Date(paper.due_date).toLocaleString('zh-CN') }}</span>
          <span v-if="paper.is_active">{{ paper.class_id ? (paper.catalog_visible ? '班级应交学生可在试卷列表查看' : '班级应交学生可通过链接访问') : (paper.catalog_visible ? '学生登录后可在试卷列表查看' : '仅通过链接访问') }}</span>
          <span v-else class="muted">已停止接收答卷（历史成绩与题面已保留）</span>
          <button v-if="paper.paper_filename" type="button" class="edu-link-pill" @click="downloadPdf(paper.id, paper.paper_filename)">
            <el-icon><Download /></el-icon>
            <span>下载 PDF 卷面</span>
          </button>
          <button v-if="paper.is_active" type="button" class="edu-link-pill" :disabled="!shareLink"
            :aria-describedby="!shareLink ? 'management-share-help' : undefined" @click="copyLink">复制提交链接</button>
          <small v-if="paper.is_active && !shareLink" id="management-share-help">请配置 VITE_PUBLIC_SITE_URL 为公开部署地址，并确认 API 可从其他设备访问。</small>
          <el-button :disabled="busy" @click="duplicateCurrent">复制为新草稿</el-button>
          <el-button v-if="paper.is_active" type="danger" plain :disabled="busy" @click="deactivateCurrent">停止接收答卷</el-button>
        </div>
        <template v-else>
          <fieldset class="publish-options" :disabled="busy">
            <legend>发布方式</legend>
            <label class="class-target">发布对象
              <select v-model="classId" aria-label="发布对象">
                <option value="">当前教学空间</option>
                <option v-for="item in classes" :key="item.id" :value="item.id" :disabled="!item.member_count">
                  {{ item.name }} · {{ item.member_count }} 人已加入
                </option>
              </select>
            </label>
            <div v-if="classId && classes.filter(item => item.member_count && item.id !== classId).length" class="extra-classes">
              <span class="muted">同时发布到其他班级（可选，每个班级生成独立试卷副本）</span>
              <label v-for="item in classes.filter(c => c.member_count && c.id !== classId)" :key="item.id">
                <input v-model="extraClassIds" type="checkbox" :value="item.id" />
                {{ item.name }} · {{ item.member_count }} 人已加入
              </label>
            </div>
            <label class="class-target">截止时间（可选）
              <input v-model="dueDateInput" type="datetime-local" aria-label="截止时间" />
            </label>
            <p v-if="classCourseLoading" class="muted" role="status">正在加载班级课程…</p>
            <p v-else-if="classCourseError" class="muted" role="alert">班级课程加载失败。<el-button text @click="loadClassCourses(classId)">重试</el-button></p>
            <label v-else-if="classCourses.length" class="class-target">所属课程
              <select v-model="courseId" aria-label="所属课程" :disabled="classCourseLoading">
                <option v-if="classCourses.length > 1" disabled value="">请选择所属课程</option>
                <option v-for="item in classCourses" :key="item.id" :value="item.id">{{ item.title || courseName(item.id) }}</option>
              </select>
            </label>
            <p v-else-if="classId" class="muted">该班暂无可发布课程，请先完成课程发布。</p>
            <p v-if="classLoadError" class="muted" role="alert">班级列表加载失败。<el-button text @click="loadClasses">重试</el-button></p>
            <p v-else class="muted"><RouterLink :to="{ name: 'teacher-classes' }">管理班级</RouterLink> · 定向发布时以发布当时已加入的学生为应交名单。</p>
            <label><input v-model="catalogVisible" type="radio" :value="true" /> 在学生试卷列表显示（也可分享链接）</label>
            <label><input v-model="catalogVisible" type="radio" :value="false" /> 仅通过分享链接访问</label>
          </fieldset>
          <p v-if="dirty" class="muted">有未保存的编辑。</p>
          <p v-if="!draft.questions.length" class="muted">发布前请至少添加一道题。</p>
          <div v-else-if="needsReview" class="muted">保存前请补全题干、选项和分值。参考答案可以稍后补全，发布前必填。
            <el-button text @click="focusQuestionError">定位第 {{ firstQuestionError + 1 }} 题</el-button>
          </div>
          <div class="actions">
            <el-button type="primary" :disabled="!canSave" @click="save">{{ retryPdfUpload ? '重试上传 PDF' : '保存草稿' }}</el-button>
            <el-button :disabled="!canPublish" @click="publish">确认发布</el-button>
          </div>
        </template>
      </section>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { Delete, Document, Download, MagicStick, Plus, Upload, UploadFilled } from '@element-plus/icons-vue'
import { isAxiosError } from 'axios'
import { examApi, type ManagedPaper, type PaperDraft, type PaperRecognition } from '@/teacher/api/exam'
import type { PaperQuestion, QuestionType } from '@/api/exam'
import { copyChatText } from '@/components/chat/copyChatText'
import { downloadExamPdf } from '@/api/examPdf'
import { teachingApi, type TeachingClass } from '@/teacher/api/teaching'
import { courseName } from '@/utils/courseNames'
import { publicSiteLink } from '@/utils/url'
import PaperQuestionFields from '@/teacher/components/PaperQuestionFields.vue'
import { formatChoice, isChoice, normalizeChoiceAnswer, paperQuestionError } from '@/teacher/utils/paperQuestion'

const route = useRoute()
const router = useRouter()
const papers = ref<ManagedPaper[]>([])
const paper = ref<ManagedPaper>()
const draft = ref<PaperDraft>()
const titleInput = ref<HTMLInputElement>()
const selectedFile = ref<File>()
const checkingPdf = ref(false)
let pdfSelection = 0
const uploadController = ref<AbortController>()
const uploadProgress = ref<number>()
const retryPdfUpload = ref(false)
const isDraggingPdf = ref(false)
const fileKey = ref(0)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const working = ref('')
const recognitionNote = ref('')
const detected = ref<PaperRecognition>()
const baseline = ref('')
const catalogVisible = ref(true)
const classes = ref<TeachingClass[]>([])
const courseTitles = ref<Record<string, string>>({})
const classId = ref('')
const extraClassIds = ref<string[]>([])
const dueDateInput = ref('')
const courseId = ref('')
const classCourses = ref<Array<{ id: string; title: string | null }>>([])
const classCourseLoading = ref(false)
const classCourseError = ref(false)
const classesLoading = ref(true)
const classLoadError = ref(false)
const dirty = computed(() => Boolean(selectedFile.value) || JSON.stringify(draft.value) !== baseline.value && !!draft.value)
const total = computed(() => draft.value?.questions.reduce((sum, item) => sum + (Number(item.score) || 0), 0) ?? 0)
const needsAnswers = computed(() => draft.value?.questions.some(item => item.content.trim() && !item.correct_answer.trim()))
const questionErrors = computed(() => draft.value?.questions.map(question => paperQuestionError(question)) || [])
const firstQuestionError = computed(() => questionErrors.value.findIndex(Boolean))
const needsReview = computed(() => firstQuestionError.value >= 0)
function focusQuestionError() {
  const index = firstQuestionError.value
  const group = document.getElementById('question-error-' + index)?.closest('fieldset')
  if (!group) return
  const errorText = questionErrors.value[index]
  const fields = Array.from(group.querySelectorAll<HTMLTextAreaElement>('textarea'))
  const target = errorText.includes('分值') ? group.querySelector<HTMLInputElement>('input[type=number]')
    : fields.find(field => !field.value.trim()) || group.querySelector<HTMLElement>('.correct-option input, .question-config ~ label select, .question-config ~ label input') || fields[0]
  target?.focus()
}
const canSave = computed(() => !busy.value && !checkingPdf.value && !!draft.value?.title.trim()
  && draft.value.questions.every(question => !paperQuestionError(question, true)))
const canPublish = computed(() => !!paper.value?.id && canSave.value && !dirty.value && Boolean(draft.value?.questions.length)
  && !needsReview.value && !classesLoading.value && !classLoadError.value
  && (!classId.value || (!classCourseLoading.value && classCourses.value.some(item => item.id === courseId.value))))
const questionTypes: Record<QuestionType, string> = {
  single_choice: '单选题', multi_choice: '多选题', judge: '判断题', short_answer: '简答题', code: '代码题',
}
const shareLink = computed(() => paper.value?.is_active
  ? publicSiteLink(router.resolve({ name: 'exam', query: { exam_id: paper.value.id } }).href)
  : '')

function detail(reason: unknown, fallback: string) {
  const message = isAxiosError(reason) && reason.response?.data?.detail
  return typeof message === 'string' ? message : fallback
}

async function run(action: () => Promise<void>, fallback: string) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await action() }
  catch (reason) { error.value = detail(reason, fallback) }
  finally { busy.value = false }
}

function apply(row: ManagedPaper, keepFile = false, keepSettings = false) {
  if ((!row.id || paper.value?.id !== row.id) && !keepSettings) {
    detected.value = undefined
    recognitionNote.value = ''
    classId.value = ''
    extraClassIds.value = []
    dueDateInput.value = ''
    courseId.value = ''
    classCourses.value = []
  }
  paper.value = row
  const source = row.authoring_draft
  draft.value = source
    ? { ...source, questions: source.questions.map(question => ({ ...question })) }
    : { title: '', description: '', questions: [] }
  baseline.value = JSON.stringify(draft.value)
  catalogVisible.value = row.is_active ? row.catalog_visible : catalogVisible.value
  if (!keepFile) {
    clearPdfSelection()
  }
  if (!row.id) return
  const index = papers.value.findIndex(item => item.id === row.id)
  if (index === -1) papers.value.unshift(row)
  else papers.value.splice(index, 1, row)
}

async function abandonEdits() {
  if (!dirty.value) return true
  try {
    await ElMessageBox.confirm('当前还有未保存的修改。要放弃这些修改吗？', '离开试卷编辑', {
      confirmButtonText: '放弃修改', cancelButtonText: '继续编辑', type: 'warning',
    })
    return true
  } catch { return false }
}

async function selectPaper(id: string) {
  if (paper.value?.id === id || !await abandonEdits()) return
  await run(async () => {
    const { data } = await examApi.managedPaper(id)
    catalogVisible.value = true
    apply(data)
    await router.replace({ query: { paper: id } })
  }, '无法打开试卷，请重试。')
}

async function create() {
  if (busy.value || !await abandonEdits()) return
  await run(async () => {
    catalogVisible.value = true
    apply({ id: '', title: '', is_active: false, catalog_visible: true, revision: 0, paper_filename: null })
    const { paper: _paper, ...otherQuery } = route.query
    await router.replace({ query: otherQuery })
  }, '无法打开新试卷编辑器，请重试。')
  titleInput.value?.focus()
}

function formatFileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

function clearPdfSelection() {
  pdfSelection++
  checkingPdf.value = false
  selectedFile.value = undefined
  retryPdfUpload.value = false
  fileKey.value++
}

async function handlePdfFile(file?: File, clearInput?: () => void) {
  if (!file) return
  const currentPaper = paper.value
  const selection = ++pdfSelection
  checkingPdf.value = true
  const signature = await file.slice(0, 5).text().catch(() => '')
  if (selection !== pdfSelection) return
  checkingPdf.value = false
  if (paper.value !== currentPaper || busy.value) return
  if (!/\.pdf$/i.test(file.name) || file.size > 10 * 1024 * 1024 || signature !== '%PDF-') {
    error.value = file.size > 10 * 1024 * 1024 ? 'PDF 卷面不能超过 10 MB。' : '无法读取有效的 PDF 卷面，请重新选择文件。'
    clearInput?.()
    clearPdfSelection()
    return
  }
  error.value = ''
  selectedFile.value = file
  retryPdfUpload.value = false
  detected.value = undefined
  recognitionNote.value = ''
  if (paper.value?.id) void recognize(file)
}

function chooseFile(event: Event) {
  const input = event.target as HTMLInputElement
  void handlePdfFile(input.files?.[0], () => { input.value = '' })
}

function onPdfDrop(event: DragEvent) {
  isDraggingPdf.value = false
  if (busy.value || paper.value?.is_active || paper.value?.published_once) return
  void handlePdfFile(event.dataTransfer?.files?.[0])
}

function setScore(question: PaperQuestion, event: Event) {
  const input = event.target as HTMLInputElement
  const score = input.valueAsNumber
  question.score = Number.isInteger(score) && score >= 1 && score <= 100 ? score : null
}

function changeQuestionType(question: PaperQuestion, type: QuestionType) {
  if (question.question_type === type) return
  if (isChoice(type) && !question.content.trim()) question.content = formatChoice('', ['', ''])
  if (!(isChoice(type) && isChoice(question.question_type))) {
    question.correct_answer = ''
    question.answer_source = null
  }
  question.question_type = type
}

function normalQuestion(value: string) { return value.normalize('NFKC').replace(/\s+/g, '') }

function applyRecognition(result: PaperRecognition) {
  if (!draft.value) return
  const previous = draft.value.questions
  draft.value.questions = result.questions.map(question => {
    const existing = previous.find(item => normalQuestion(item.content) === normalQuestion(question.content)
      && item.question_type === question.question_type)
    return existing ? {
      ...question,
      correct_answer: existing.correct_answer,
      knowledge_tag: existing.knowledge_tag,
      answer_source: existing.answer_source,
      score: existing.score ?? question.score,
    } : question
  })
  recognitionNote.value = [
    `已填入 ${result.questions.length} 道题，请对照卷面核对。`,
    ...result.warnings,
    result.questions.some(item => item.score == null) ? '未识别到的分值已留空。' : '',
  ].filter(Boolean).join(' ')
  detected.value = undefined
}

async function recognize(file?: File) {
  const id = paper.value?.id
  if (!id || busy.value) return
  await run(() => inspectPdf(id, file), 'PDF 题目识别失败，请重试。')
}

function hasEnteredQuestions() {
  return draft.value?.questions.some(item => item.content.trim() || item.correct_answer.trim() || item.knowledge_tag.trim())
}

async function inspectPdf(id: string, file?: File) {
  working.value = '正在识别 PDF 题目…'
  const controller = new AbortController()
  uploadController.value = controller
  uploadProgress.value = undefined
  try {
    const { data } = await examApi.recognizePaper(id, file, {
      signal: controller.signal,
      onUploadProgress: ({ progress }) => {
        if (file && progress !== undefined) uploadProgress.value = Math.round(progress * 100)
      },
    })
    if (hasEnteredQuestions()) {
      detected.value = data
      recognitionNote.value = data.warnings.join(' ')
    } else applyRecognition(data)
  } catch (reason) {
    if (!controller.signal.aborted) throw reason
    recognitionNote.value = '已取消等待识别，现有题目未修改。可再次从 PDF 识别题目。'
  } finally {
    working.value = ''
    uploadController.value = undefined
  }
}

async function replaceWithDetected() {
  if (!detected.value) return
  try {
    await ElMessageBox.confirm('匹配的题目会保留已录入答案，其他题目将改为本次识别结果。', '应用识别结果', {
      confirmButtonText: '应用题目', cancelButtonText: '保留现有题目',
    })
  } catch { return }
  if (detected.value) applyRecognition(detected.value)
}

async function generateAnswers() {
  const id = paper.value?.id
  const questions = draft.value?.questions.filter(item => item.content.trim() && !item.correct_answer.trim()).slice(0, 12)
  if (!id || !questions?.length) return
  await run(async () => {
    working.value = '本地 Qwen 正在起草参考答案…'
    try {
      const { data } = await examApi.draftPaperAnswers(id, questions)
      for (const item of data.items) {
        const question = questions[item.number - 1]
        if (!question || question.correct_answer.trim()) continue
        question.correct_answer = item.answer
        question.answer_source = 'model'
      }
      notice.value = data.items.length
        ? `已起草 ${data.items.length} 道题的参考答案。请核对，缺少的可重试或导入。`
        : '没有得到格式可用的参考答案，可重试或导入教师 JSON。'
    } finally { working.value = '' }
  }, '本地模型未能生成参考答案。')
}

async function importAnswers(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !draft.value) return
  await run(async () => {
    if (file.size > 256 * 1024) {
      error.value = '请选择不超过 256 KB 的教师试卷草稿 JSON。'
      return
    }
    let rows: unknown
    try { rows = JSON.parse((await file.text()).replace(/^\uFEFF/, '')).questions }
    catch { error.value = '无法读取教师试卷草稿 JSON。'; return }
    if (!Array.isArray(rows)) { error.value = '教师试卷草稿 JSON 缺少 questions。'; return }
    let filled = 0
    for (const question of draft.value?.questions ?? []) {
      const matches = rows.filter(item => item && typeof item.content === 'string'
        && normalQuestion(item.content) === normalQuestion(question.content)
        && item.question_type === question.question_type)
      if (matches.length !== 1 || !question.content.trim()) continue
      const entry = matches[0]
      if (!question.correct_answer.trim() && typeof entry.correct_answer === 'string'
          && entry.correct_answer.trim() && entry.correct_answer.length <= 5000) {
        question.correct_answer = entry.correct_answer.trim()
        question.answer_source = null
        filled++
      }
      if (question.score == null && Number.isInteger(entry.score) && entry.score >= 1 && entry.score <= 100) question.score = entry.score
      if (!question.knowledge_tag.trim() && typeof entry.knowledge_tag === 'string') question.knowledge_tag = entry.knowledge_tag.slice(0, 128)
    }
    notice.value = filled ? `已按题干匹配补齐 ${filled} 道题的参考答案。` : '没有找到需要填入的匹配答案，请核对是否选择了对应试卷的 JSON。'
  }, '无法导入参考答案。')
}

async function addQuestion() {
  draft.value?.questions.push({ question_type: 'short_answer', content: '', correct_answer: '', score: 5, knowledge_tag: '' })
  await nextTick()
  document.querySelector<HTMLTextAreaElement>('.question:last-of-type textarea')?.focus()
}

async function save() {
  if (!paper.value || !draft.value || !canSave.value) return
  const current = paper.value
  const { id, revision } = current
  const data: PaperDraft = {
    ...draft.value,
    questions: draft.value.questions.map(question => isChoice(question.question_type)
      ? { ...question, correct_answer: normalizeChoiceAnswer(question.correct_answer) }
      : question),
  }
  await run(async () => {
    const files = selectedFile.value
    const changed = JSON.stringify(data) !== baseline.value
    const saved = !id
      ? (await examApi.createPaper(data)).data
      : changed ? (await examApi.savePaper(id, revision, data)).data : current
    if (!id || changed) apply(saved, !!files, true)
    if (!id) await router.replace({ query: { ...route.query, paper: saved.id } })
    if (files) {
      const controller = new AbortController()
      uploadController.value = controller
      uploadProgress.value = undefined
      working.value = '正在上传 PDF 卷面…'
      try {
        const { data: uploaded } = await examApi.uploadPaperPdf(saved.id, saved.revision, files, {
          signal: controller.signal,
          onUploadProgress: ({ progress }) => {
            if (progress !== undefined) uploadProgress.value = Math.round(progress * 100)
          },
        })
        apply(uploaded)
      } catch (reason) {
        retryPdfUpload.value = true
        if (!controller.signal.aborted) throw reason
        notice.value = '草稿已保存，已取消等待上传 PDF。'
        return
      } finally {
        working.value = ''
        uploadController.value = undefined
      }
      if (!hasEnteredQuestions()) {
        try { await inspectPdf(saved.id) }
        catch (reason) { error.value = detail(reason, '草稿和卷面已保存，PDF 题目识别失败，可重试。') }
      }
    }
    notice.value = '草稿已保存。'
  }, '草稿未能完整保存，请核对修改及 PDF 后重试。')
}

async function publish() {
  if (!paper.value || !canPublish.value) return
  const { id, revision } = paper.value
  const visible = catalogVisible.value
  const target = classes.value.find(item => item.id === classId.value)
  const selectedClassIds = target ? [target.id, ...extraClassIds.value.filter(cid => cid !== target.id)] : []
  const course = classCourses.value.find(item => item.id === courseId.value)
  const dueIso = dueDateInput.value ? new Date(dueDateInput.value).toISOString() : null
  const scope = target
    ? selectedClassIds.length > 1
      ? `将同时发布到 ${selectedClassIds.length} 个班级（每个班级生成独立试卷并锁定各自应交名单）。`
      : `仅「${target.name}」发布时已加入的学生可以查看和提交。发布时将锁定应交名单和所属课程「${course?.title || courseName(course?.id || '')}」。`
    : '同一教学空间内可访问该试卷的学生可以查看和提交。'
  try {
    await ElMessageBox.confirm(
      `${scope}${visible ? '试卷将在列表显示。' : '试卷通过分享链接访问。'}请确认题干和 PDF 都不含参考答案。`,
      '确认发布试卷', { confirmButtonText: '发布试卷', cancelButtonText: '继续编辑', type: 'warning' },
    )
  } catch { return }
  if (paper.value?.id !== id || paper.value.revision !== revision || classId.value !== (target?.id || '')
    || courseId.value !== (course?.id || '') || !canPublish.value) return
  await run(async () => {
    const { data } = await examApi.publishPaper(
      id, revision, visible, target?.id, course?.id,
      { classIds: selectedClassIds.length > 1 ? selectedClassIds : undefined, dueDate: dueIso },
    )
    if (data.published_exams?.length) {
      for (const extra of data.published_exams.slice(1)) {
        if (!papers.value.some(item => item.id === extra.id)) papers.value.unshift(extra)
      }
    }
    apply(data)
    notice.value = selectedClassIds.length > 1
      ? `已发布到 ${selectedClassIds.length} 个班级。`
      : (visible ? '试卷已发布到学生试卷列表。' : '试卷已发布，仅通过链接访问。')
  }, '发布失败，请检查题目和参考答案。')
}

async function deactivateCurrent() {
  if (!paper.value || !paper.value.is_active) return
  const { id, revision, title } = paper.value
  try {
    await ElMessageBox.confirm(
      `停用「${title}」后，学生将无法再提交新答卷，已提交记录与成绩会保留。`,
      '停止接收答卷', { confirmButtonText: '确认停用', cancelButtonText: '取消', type: 'warning' },
    )
  } catch { return }
  await run(async () => {
    const { data } = await examApi.deactivatePaper(id, revision)
    apply(data)
    notice.value = '已停止接收答卷。'
  }, '停用试卷失败，请刷新后重试。')
}

async function duplicateCurrent() {
  if (!paper.value) return
  const id = paper.value.id
  await run(async () => {
    const { data } = await examApi.duplicatePaper(id)
    apply(data)
    await router.replace({ query: { paper: data.id } })
    notice.value = '已复制为新草稿，可修改后重新发布。'
  }, '复制试卷失败，请重试。')
}

async function loadClasses() {
  classesLoading.value = true
  classLoadError.value = false
  try {
    const { data } = await teachingApi.list()
    classes.value = data.items
    courseTitles.value = data.course_titles ?? {}
  }
  catch { classLoadError.value = true }
  finally { classesLoading.value = false }
}

let courseRequest = 0
async function loadClassCourses(id: string) {
  const request = ++courseRequest
  classCourses.value = []
  courseId.value = ''
  classCourseError.value = false
  classCourseLoading.value = Boolean(id)
  if (!id) return
  try {
    const { data } = await teachingApi.detail(id)
    if (request !== courseRequest || id !== classId.value) return
    classCourses.value = data.progress_courses ?? []
    courseId.value = classCourses.value.length === 1 ? classCourses.value[0].id : ''
  } catch {
    if (request === courseRequest) classCourseError.value = true
  } finally {
    if (request === courseRequest) classCourseLoading.value = false
  }
}

function downloadPdf(id: string, filename: string) {
  void run(() => downloadExamPdf(id, filename), '无法下载 PDF 卷面。')
}

async function copyLink() {
  if (!shareLink.value) return
  await run(async () => {
    await copyChatText(shareLink.value)
    notice.value = '提交链接已复制。'
  }, '无法复制链接，请到「分享已有试卷」手动复制。')
}

onMounted(async () => {
  void loadClasses()
  loading.value = true
  try {
    papers.value = (await examApi.listManagedPapers()).data.items
    if (!paper.value && typeof route.query.paper === 'string') await selectPaper(route.query.paper)
    else if (papers.value.length && !paper.value) await selectPaper(papers.value[0].id)
  } catch (reason) { error.value = detail(reason, '无法读取我的试卷。') }
  finally { loading.value = false }
})

function beforeUnload(event: BeforeUnloadEvent) {
  if (dirty.value || busy.value) { event.preventDefault(); event.returnValue = '' }
}
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeUnmount(() => {
  uploadController.value?.abort()
  window.removeEventListener('beforeunload', beforeUnload)
})
onBeforeRouteLeave(() => !busy.value && abandonEdits())
watch(classId, id => { void loadClassCourses(id) })
</script>

<style scoped>
.exam-management { max-width: 1240px; margin: 0 auto; color: var(--edu-ink); }
.management-header, .editor-heading, .actions { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
.management-header { margin-bottom: 16px; }
h1, h2, p { margin: 0 0 8px; }
.manager-grid { display: grid; grid-template-columns: minmax(190px, 27%) minmax(0, 1fr); gap: 14px; align-items: start; }
.panel { background: var(--edu-surface); border: 1px solid var(--edu-border); border-radius: 14px; padding: 16px; min-width: 0; overflow: hidden; }
.paper-list { list-style: none; padding: 0; margin: 0; display: grid; gap: 6px; min-width: 0; }
.paper-list li { min-width: 0; }
.paper-list button { box-sizing: border-box; display: flex; align-items: center; width: 100%; max-width: 100%; overflow: hidden; justify-content: space-between; gap: 8px; text-align: left; padding: 10px 12px; transition: background-color 150ms ease, border-color 150ms ease; }
.paper-list button:hover:not(:disabled) { border-color: var(--edu-accent); background: #f8fafc; }
.paper-list button[aria-current] { background: var(--edu-soft); border-color: var(--edu-accent); color: var(--edu-accent); }
.paper-item-title { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 14px; }
.paper-badge { flex: none; white-space: nowrap; padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #eef2f8; color: #4b5b76; }
.paper-badge.active { background: #e4fbf6; color: #087a79; }
.paper-badge.stopped { background: #fff4e1; color: #8a5200; }
.editor-empty { display: grid; place-items: center; min-height: 300px; }
fieldset { border: 0; padding: 0; min-width: 0; margin: 0 0 12px; }
.question, .publish-options { border: 1px solid var(--edu-border); border-radius: 12px; padding: 16px; margin: 18px 0 14px; background: #fafcff; }
.publish-options { background: var(--edu-surface); }
.question legend, .publish-options legend { padding: 0 8px; font-weight: 650; color: var(--edu-ink); font-size: 14px; }
label { display: grid; gap: 6px; margin-bottom: 10px; font-size: 14px; }
input, textarea, select, button:not(.el-button) { font: inherit; min-width: 0; }
.management-header h1 { font-size: 24px; }
.panel h2 { font-size: 18px; }
.management-header p { font-size: 14px; line-height: 1.6; }
input:not([type=radio]):not([type=checkbox]):not([type=file]), textarea, select { box-sizing: border-box; width: 100%; color: inherit; border: 1px solid var(--el-border-color); border-radius: var(--edu-radius-sm); background-color: var(--edu-surface); }
input:not([type=radio]):not([type=checkbox]):not([type=file]) { height: 44px; padding: 0 12px; }
textarea { padding: 10px 12px; line-height: 1.6; resize: vertical; }
input:not([type=radio]):not([type=checkbox]):not([type=file]):focus-visible, textarea:focus-visible { outline: none; border-color: var(--edu-accent); box-shadow: var(--edu-focus-ring); }
.sr-file-input { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
.error-banner, .notice-banner { padding: 10px 14px; border-radius: 10px; margin: 0 0 12px; font-size: 13.5px; line-height: 1.5; }
.error-banner { background: #fff1ec; border: 1px solid #efc1b8; color: var(--edu-danger); }
.notice-banner { background: var(--edu-soft); border: 1px solid #9fd5d4; color: var(--edu-ink); }
.sr-file-input:focus-visible + .pdf-dropzone, .sr-file-input:focus-visible + .json-import-btn { outline: 2px solid var(--edu-accent); outline-offset: 2px; }
.pdf-upload-card { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; margin: 14px 0; padding: 14px; border: 1px solid var(--edu-border); border-radius: 12px; background: var(--edu-surface); }
.pdf-card-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; }
.pdf-section-title { margin: 0; font-size: 14px; font-weight: 600; color: var(--edu-ink); }
.pdf-download-btn { display: inline-flex; align-items: center; gap: 6px; min-height: 34px; padding: 0 10px; border: 1px solid var(--edu-border); border-radius: 8px; background: var(--edu-surface); color: var(--edu-accent); font-size: 13px; font-weight: 500; cursor: pointer; max-width: 100%; }
.pdf-download-btn span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pdf-download-btn:hover:not(:disabled) { background: var(--edu-soft); border-color: var(--edu-accent); }
.pdf-dropzone { border: 1.5px dashed #b9c9de; border-radius: 12px; background: #f8fbfb; transition: border-color var(--edu-transition), background-color var(--edu-transition); }
.pdf-dropzone.dragging { border-color: var(--edu-accent); background: var(--edu-soft); }
.pdf-dropzone.has-file { border-style: solid; border-color: var(--edu-border); background: #f8fbfb; }
.pdf-dropzone-empty { display: grid; justify-items: center; gap: 6px; margin: 0; padding: 20px 16px; text-align: center; cursor: pointer; }
.pdf-dropzone-empty:hover { background: var(--edu-soft); border-radius: 11px; }
.pdf-dropzone-empty strong { font-size: 14px; color: var(--edu-ink); }
.pdf-dropzone-empty .muted { font-size: 12.5px; margin: 0; }
.pdf-upload-icon { display: grid; place-items: center; width: 42px; height: 42px; border-radius: 12px; background: var(--edu-soft); color: var(--edu-accent); font-size: 22px; }
.pdf-file-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 14px; }
.pdf-file-info { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1 1 200px; }
.pdf-doc-icon { display: grid; place-items: center; flex: none; width: 38px; height: 38px; border-radius: 10px; background: var(--edu-soft); color: var(--edu-accent); font-size: 20px; }
.pdf-file-meta { display: grid; gap: 2px; min-width: 0; }
.pdf-file-name { font-size: 14px; font-weight: 600; color: var(--edu-ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pdf-file-size { font-size: 12px; color: var(--edu-muted); }
.pdf-file-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.pdf-reselect-btn, .json-import-btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; box-sizing: border-box; height: 36px; margin: 0; padding: 0 12px; border: 1px solid var(--el-border-color); border-radius: 8px; background: var(--edu-surface); color: var(--edu-ink); font-size: 13.5px; font-weight: 500; cursor: pointer; white-space: nowrap; transition: border-color var(--edu-transition), color var(--edu-transition), background-color var(--edu-transition); }
.pdf-reselect-btn:hover, .json-import-btn:hover { border-color: var(--edu-accent); color: var(--edu-accent); background: var(--edu-soft); }
.json-import-btn { height: 40px; }
.pdf-file-actions .el-button { height: 36px; }
.pdf-status-bar { margin: 0; padding: 8px 12px; border-radius: 8px; background: var(--edu-soft); color: var(--edu-ink); font-size: 13px; line-height: 1.5; }
.answer-toolbar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin: 14px 0 18px; padding: 12px 14px; border: 1px solid var(--edu-border); border-radius: 12px; background: #f8fbfb; }
.answer-copy { display: grid; gap: 2px; min-width: 0; flex: 1 1 220px; }
.answer-copy strong { font-size: 14px; color: var(--edu-ink); }
.answer-copy .muted { font-size: 12.5px; margin: 0; }
.answer-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.answer-actions .el-button { height: 40px; margin-left: 0; }
.question-config { display: grid; grid-template-columns: minmax(0, 1fr) minmax(72px, 0.5fr) minmax(0, 1fr) auto; gap: 10px; align-items: end; margin-bottom: 10px; }
.question-config label { margin-bottom: 0; }
.remove-question-btn { display: inline-flex; align-items: center; justify-content: center; gap: 4px; height: 44px; padding: 0 12px; border: 1px solid var(--edu-border); border-radius: var(--edu-radius-sm); background: var(--edu-surface); color: var(--edu-muted); font-size: 13.5px; white-space: nowrap; transition: color var(--edu-transition), border-color var(--edu-transition), background-color var(--edu-transition); }
.remove-question-btn:hover:not(:disabled) { color: var(--edu-danger); border-color: #efc1b8; background: #fff1ec; }
.recognition-panel { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; justify-content: space-between; margin: 12px 0; border: 1px solid #9fd5d4; border-radius: 10px; padding: 10px 12px; background: var(--edu-soft); }
.recognition-panel p { margin: 0; font-size: 13.5px; }
.recognition-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.published-actions { justify-content: flex-start; }
.publish-options label { display: flex; }
.publish-options .class-target { display: grid; max-width: 360px; gap: 6px; margin-bottom: 8px; }
.extra-classes { display: grid; gap: 4px; margin: 4px 0 8px; }
.extra-classes label { align-items: center; gap: 6px; }
.extra-classes input[type=checkbox] { width: auto; }
input[type=radio], input[type=checkbox] { accent-color: var(--edu-accent); }
.publish-options a { color: var(--edu-accent); }
button:not(.el-button):not(.edu-link-pill) { cursor: pointer; color: inherit; padding: 7px; border: 1px solid var(--edu-border); border-radius: 7px; background: var(--edu-surface); }
.muted, .management-header p, .question p { color: var(--edu-muted); }
.field-error, .question .field-error { color: var(--edu-danger); font-size: 13px; margin: 0 0 10px; }
.upload-transfer { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 10px; }
pre, strong { white-space: pre-wrap; overflow-wrap: anywhere; }
@media (max-width: 920px) {
  .question-config { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .question, .publish-options { padding: 12px; }
  .answer-actions { width: 100%; }
  .answer-actions > * { max-width: 100%; white-space: normal; }
}
@media (max-width: 740px) {
  .manager-grid { grid-template-columns: minmax(0, 1fr); }
  .pdf-file-actions, .answer-actions { width: 100%; }
  .pdf-file-actions > *, .answer-actions > * { flex: 1 1 auto; }
}
</style>
