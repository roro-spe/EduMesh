<template>
  <div class="learning-page">
    <header class="page-intro">
      <div><h1>学习中心</h1><p>跟踪课程章节，调整学习计划，并完成薄弱点复测。</p></div>
      <el-button :loading="loading" @click="load">刷新</el-button>
    </header>
    <el-alert v-if="error" title="学习数据加载失败，请重试。" type="error" show-icon :closable="false"><el-button text @click="load">重试</el-button></el-alert>
    <el-card v-if="loading && !loaded" shadow="never" role="status" aria-label="正在加载学习数据"><el-skeleton :rows="6" animated /></el-card>
    <template v-else>
      <section class="card">
        <div class="heading"><h2>章节进度</h2><span>{{ completedCount }}/{{ summary.progress.length }} 已完成</span></div>
        <el-empty v-if="!summary.progress.length" description="还没有章节学习记录。进入课程页面后可以更新章节进度。" />
        <section v-for="group in courseProgress" :key="group.id" class="course-progress">
          <h3>{{ group.title }} <small>{{ group.done }}/{{ group.items.length }} 已完成</small></h3>
          <div class="row-list">
            <article v-for="item in group.items" :key="item.chapter_id">
              <div class="progress-copy"><strong>{{ chapterLabel(item) }}</strong></div>
              <select :value="item.status" class="progress-select" :aria-label="`章节进度 · ${chapterLabel(item)}`"
                :disabled="savingProgress.has(item)" @change="changeProgress(item, ($event.target as HTMLSelectElement).value as ProgressStatus)">
                <option value="not_started">未开始</option>
                <option value="in_progress">进行中</option>
                <option value="completed">已完成</option>
              </select>
            </article>
          </div>
        </section>
      </section>

      <section class="card">
        <div class="heading"><h2>学习计划</h2><el-button type="primary" size="small" @click="openCreatePlan">新建计划</el-button></div>
        <el-empty v-if="!summary.plans.length" description="暂无学习计划" />
        <div v-else class="plan-list">
          <article v-for="plan in summary.plans" :key="plan.id" class="plan-card">
            <div class="plan-heading"><div><strong>{{ plan.title }}</strong><small>{{ planSchedule(plan) }} · {{ taskStatus(plan.status || 'active') }}</small></div><el-button size="small" @click="togglePlan(plan)">{{ openPlanId === plan.id ? '收起任务' : '编辑任务' }}</el-button></div>
            <div v-if="openPlanId === plan.id" class="plan-tasks">
              <el-empty v-if="!plan.tasks?.length" description="计划中还没有任务" :image-size="48" />
              <article v-for="(task, index) in plan.tasks || []" :key="task.id" class="task-row">
                <div class="task-copy"><strong>{{ taskLabel(task) }}</strong><small>{{ task.due_at ? `截止 ${formatDate(task.due_at)}` : '未设置截止日期' }} · {{ taskStatus(task.status) }}</small><details v-if="task.practice_questions?.length" class="practice-questions"><summary>查看练习题 · {{ task.practice_questions.length }} 题</summary><ol><li v-for="(question, index) in task.practice_questions" :key="index">{{ question }}</li></ol></details></div>
                <div class="task-actions">
                  <el-button v-if="index > 0" text size="small" @click="moveTask(plan, index, -1)">上移</el-button>
                  <el-button v-if="index < (plan.tasks?.length || 1) - 1" text size="small" @click="moveTask(plan, index, 1)">下移</el-button>
                  <el-button text size="small" @click="editTask(task)">编辑</el-button>
                  <el-button v-if="task.status !== 'completed'" text size="small" :loading="savingTask === task.id" @click="completeTask(task)">完成</el-button>
                  <el-button v-if="task.status === 'completed' && isExamTask(task)" text size="small" type="primary" @click="previewRetest(task)">复测</el-button>
                </div>
              </article>
              <el-button type="primary" plain size="small" @click="addTask(plan)">添加计划任务</el-button>
            </div>
          </article>
        </div>
      </section>

      <section class="card">
        <div class="heading"><h2>待办任务</h2><span>{{ openTasks.length }} 项</span></div>
        <el-empty v-if="!openTasks.length" description="暂无待办任务" />
        <div v-else class="row-list">
          <article v-for="task in openTasks" :key="task.id">
            <div><strong>{{ taskLabel(task) }}</strong><small>{{ task.knowledge_tag || '学习任务' }}</small><details v-if="task.practice_questions?.length" class="practice-questions"><summary>查看练习题 · {{ task.practice_questions.length }} 题</summary><ol><li v-for="(question, index) in task.practice_questions" :key="index">{{ question }}</li></ol></details></div>
            <div class="task-actions">
              <RouterLink v-if="task.source_type === 'assigned_exam' && task.course_id"
                :to="{ name: 'qa', query: { course_id: task.course_id } }">课程补学</RouterLink>
              <el-button v-if="task.source_type !== 'assigned_exam'" size="small" @click="editTask(task)">编辑</el-button>
              <el-button size="small" :loading="savingTask === task.id" @click="completeTask(task)">标记完成</el-button>
            </div>
          </article>
        </div>
      </section>

      <section class="card">
        <div class="heading"><h2>薄弱点复测</h2></div>
        <p class="hint">草稿显示题目预览；确认后开始作答，系统会返回与原测试的分数对比。</p>
        <div v-if="completedExamTasks.length" class="row-list">
          <article v-for="task in completedExamTasks" :key="`exam-${task.id}`">
            <div><strong>{{ taskLabel(task) }}</strong><small>{{ task.source_type === 'assigned_exam' ? '教师布置' : '考试薄弱点' }} · {{ task.knowledge_tag || task.weak_point || '查看题目生成复测' }}</small></div>
            <el-button size="small" type="primary" :loading="retestLoading" @click="previewRetest(task)">生成复测草稿</el-button>
          </article>
        </div>
        <div v-if="summary.retests.length" class="row-list">
          <article v-for="item in summary.retests" :key="item.id">
            <div><strong>{{ item.title || `复测：${item.knowledge_tag || '薄弱点'}` }}</strong><small>{{ item.weak_points?.join('、') || item.knowledge_tag || '复测记录' }}</small></div>
            <el-button v-if="item.status === 'draft'" size="small" type="primary" @click="openDraft(item)">查看预览</el-button>
            <el-button v-else-if="item.status === 'pending'" size="small" type="primary" @click="openRetest(item.id)">继续作答</el-button>
            <el-button v-else-if="item.status === 'completed'" size="small" @click="openRetest(item.id)">查看分数对比</el-button>
            <el-tag v-else>{{ item.status }}</el-tag>
          </article>
        </div>
        <el-empty v-if="!summary.retests.length && !completedExamTasks.length" description="暂无复测记录。完成考试薄弱点任务后，可从这里发起复测。" />
      </section>
    </template>

    <el-dialog v-model="planDialog" @opened="planTitleError ? planTitleInput?.focus() : planTaskInput?.focus()" title="新建学习计划" width="min(560px, 94vw)" :close-on-click-modal="false">
      <el-form label-position="top" @submit.prevent="createPlan">
        <el-form-item label="计划标题" required :error="planTitleError">
          <el-input ref="planTitleInput" v-model="planTitle" maxlength="200" show-word-limit :aria-invalid="!!planTitleError" aria-required="true" />
        </el-form-item>
        <el-form-item label="任务（每行一项）" required :error="planTaskError">
          <el-input ref="planTaskInput" v-model="planTaskText" type="textarea" :rows="4" placeholder="例如：复习 Python 装饰器" :aria-invalid="!!planTaskError" aria-required="true" />
        </el-form-item>
      </el-form>
      <template #footer><el-button @click="planDialog = false">取消</el-button><el-button type="primary" :loading="savingPlan" :disabled="!!(planTitleError || planTaskError)" @click="createPlan">创建计划</el-button></template>
    </el-dialog>
    <el-dialog v-model="taskDialog" @opened="taskTitleInput?.focus()" :title="editingTask ? '编辑学习任务' : '添加计划任务'" width="min(520px, 94vw)" :close-on-click-modal="false">
      <el-form label-position="top" @submit.prevent="saveTask">
        <el-form-item label="任务名称" required :error="taskTitleError">
          <el-input ref="taskTitleInput" v-model="taskTitle" maxlength="200" show-word-limit :aria-invalid="!!taskTitleError" aria-required="true" />
        </el-form-item>
        <el-form-item label="截止日期"><el-date-picker v-model="taskDue" type="date" value-format="YYYY-MM-DD" placeholder="选择日期" clearable /></el-form-item>
      </el-form>
      <template #footer><el-button @click="taskDialog = false">取消</el-button><el-button type="primary" :loading="savingTask === 'dialog'" :disabled="!!taskTitleError" @click="saveTask">保存任务</el-button></template>
    </el-dialog>
    <el-dialog v-model="retestDialog" :title="retest?.status === 'completed' ? '复测结果对比' : '复测题目'" width="min(720px, 96vw)" :close-on-click-modal="false" @closed="clearRetestState">
      <div v-if="retestLoading" class="loading" role="status">正在读取复测…</div>
      <template v-else-if="draftPreview">
        <p class="hint">{{ draftPreview.title }} · {{ draftPreview.questions?.length || 0 }} 道题目。检查题目后确认创建复测。</p>
        <ol class="question-list"><li v-for="question in draftPreview.questions || []" :key="question.question_id"><strong>第 {{ question.question_no }} 题</strong><p>{{ question.content }}</p><small>{{ question.knowledge_tag || question.question_type }} · {{ question.full_score }} 分</small></li></ol>
      </template>
      <template v-else-if="retest?.status === 'completed'">
        <el-alert :title="comparisonText" type="success" :closable="false" show-icon />
        <p class="score-line">原测试：{{ currentResult?.original?.score ?? '—' }} / {{ currentResult?.original?.full_score ?? '—' }} 分；复测：{{ currentResult?.score ?? '—' }} / {{ currentResult?.full_score ?? '—' }} 分</p>
        <p v-if="currentResult?.remaining_weak_points?.length" class="hint">仍需巩固：{{ currentResult.remaining_weak_points.join('、') }}</p>
        <div v-for="(answer, idx) in currentResult?.answers || []" :key="answer.question_id" class="answer-feedback">
          <strong>第 {{ retestQuestionNo(answer.question_id, idx) }} 题 · {{ answer.correct ? '回答正确' : '需要再练习' }}<template v-if="answer.score != null && answer.full_score != null">（{{ answer.score }} / {{ answer.full_score }} 分）</template></strong>
          <p v-if="answer.answer">我的作答：{{ answer.answer }}<template v-if="answer.correct_answer"> ｜ 参考答案：{{ answer.correct_answer }}</template></p>
          <p>{{ answer.feedback }}</p>
        </div>
      </template>
      <template v-else-if="retest">
        <p class="hint">提交后由系统评分，并显示与原测试的分数变化。</p>
        <el-form label-position="top">
          <el-form-item v-for="question in retest.questions" required
            :error="answers[question.question_id]?.trim() ? '' : '请填写本题答案'" :key="question.question_id" :label="`第 ${question.question_no} 题 · ${question.full_score} 分`"><div class="question-prompt">{{ question.content }}</div><el-input v-model="answers[question.question_id]" aria-required="true" :aria-invalid="!answers[question.question_id]?.trim()" type="textarea" :rows="3" placeholder="填写你的答案" /></el-form-item></el-form>
      </template>
      <template #footer><el-button @click="retestDialog = false">关闭</el-button><el-button v-if="draftPreview" type="primary" :loading="confirming" @click="confirmDraft">确认创建并开始</el-button><el-button v-else-if="retest && retest.status !== 'completed'" type="primary" :loading="submittingAnswers" :disabled="!answersComplete" @click="submitAnswers">提交作答</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElDatePicker, ElMessage, type InputInstance } from 'element-plus'
import 'element-plus/es/components/date-picker/style/css'
import { learningApi, type LearningPlan, type LearningProgress, type LearningRetest, type LearningSummary, type LearningTask, type ProgressStatus, type RetestDraft } from '@/api/learning'
import { courseName } from '@/utils/courseNames'

function chapterLabel(item: LearningProgress) {
  const title = item.title?.trim()
  const placeholder = /^讲义章节\s*#(\d+)$/.exec(title || '')
  if (placeholder) return '第 ' + placeholder[1] + ' 节讲义（标题暂不可用）'
  if (title) return title
  const raw = item.chapter_id || ''
  const match = /^[0-9a-f]{8}-[0-9a-f-]{27}:(\d+)$/i.exec(raw)
  if (match) return `第 ${Number(match[1]) + 1} 章（标题暂不可用）`
  return '课程章节（标题暂不可用）'
}

function taskLabel(task: LearningTask) {
  const title = task.title.trim()
  if (title && !/^\p{N}+$/u.test(title)) return title
  return title ? `学习任务 ${title}` : '未命名学习任务'
}

const loading = ref(false), loaded = ref(false), error = ref(false)
const planDialog = ref(false), taskDialog = ref(false), retestDialog = ref(false)
const savingPlan = ref(false), savingTask = ref(''), confirming = ref(false), submittingAnswers = ref(false), retestLoading = ref(false)
const openPlanId = ref(''), planTitle = ref('本周学习计划'), planTaskText = ref(''), taskTitle = ref(''), taskDue = ref('')
const planTitleInput = ref<InputInstance>(), planTaskInput = ref<InputInstance>(), taskTitleInput = ref<InputInstance>()
const planTasks = computed(() => planTaskText.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean))
const planTitleError = computed(() => planTitle.value.trim() ? '' : '请填写计划标题')
const planTaskError = computed(() => {
  if (!planTasks.value.length) return '请至少填写一项学习任务'
  if (planTasks.value.length > 50) return '一个计划最多包含 50 项任务'
  if (planTasks.value.some(title => title.length > 200)) return '每项任务名称最多 200 字'
  return ''
})
const taskTitleError = computed(() => taskTitle.value.trim() ? '' : '请填写任务名称')
const editingTask = ref<LearningTask | null>(null), targetPlan = ref<LearningPlan | null>(null)
const draftPreview = ref<RetestDraft | null>(null), retest = ref<LearningRetest | null>(null), answers = ref<Record<string, string>>({})
const summary = ref<LearningSummary>({ progress: [], plans: [], tasks: [], retests: [] })
const savingProgress = ref(new Set<LearningProgress>())
const courseProgress = computed(() => {
  const groups = new Map<string, { id: string; title: string; done: number; items: LearningProgress[] }>()
  for (const item of summary.value.progress) {
    const group = groups.get(item.course_id) || {
      id: item.course_id, title: item.course_title || courseName(item.course_id), done: 0, items: [],
    }
    if (item.course_title) group.title = item.course_title
    if (item.status === 'completed') group.done++
    group.items.push(item)
    groups.set(group.id, group)
  }
  return Array.from(groups.values())
})
const completedCount = computed(() => summary.value.progress.filter(x => x.status === 'completed').length)
const openTasks = computed(() => summary.value.tasks.filter(task => !['completed', 'cancelled'].includes(task.status)))
function isExamTask(task: LearningTask) {
  return task.source_type === 'exam' || task.source_type === 'assigned_exam'
}
const completedExamTasks = computed(() => summary.value.tasks.filter(task => isExamTask(task) && task.status === 'completed'))
const comparisonText = computed(() => {
  const delta = currentResult.value?.comparison?.score_delta
  if (delta === null || delta === undefined) return '复测已完成，暂时没有可用的原测试分数用于比较。'
  return `较原测试${delta > 0 ? '提高' : delta < 0 ? '下降' : '持平'} ${Math.abs(delta)} 分。`
})
const currentResult = computed(() => retest.value?.result ?? retest.value)
function retestQuestionNo(questionId: string, fallbackIndex: number) {
  return retest.value?.questions?.find(item => item.question_id === questionId)?.question_no ?? (fallbackIndex + 1)
}
function syncTaskInState(updated: LearningTask) {
  const topIndex = summary.value.tasks.findIndex(item => item.id === updated.id)
  if (topIndex >= 0) Object.assign(summary.value.tasks[topIndex], updated)
  else summary.value.tasks.push(updated)
  for (const plan of summary.value.plans) {
    const planTask = plan.tasks?.find(item => item.id === updated.id)
    if (planTask) Object.assign(planTask, updated)
  }
}
async function load() {
  loading.value = true; error.value = false
  try {
    const data = (await learningApi.summary()).data
    summary.value = { ...data, retests: data.retests.map(item => ({ ...item, title: item.title || `复测：${item.knowledge_tag || '薄弱点'}`, weak_points: item.weak_points || (item.knowledge_tag ? [item.knowledge_tag] : []) })) }
    loaded.value = true
  }
  catch { error.value = true }
  finally { loading.value = false }
}
async function changeProgress(item: LearningProgress, status: ProgressStatus) {
  if (savingProgress.value.has(item)) return
  savingProgress.value.add(item)
  const previous = item.status
  item.status = status
  try { await learningApi.updateProgress(item.course_id, item.chapter_id, status); ElMessage.success('章节进度已保存') }
  catch { item.status = previous; ElMessage.error('章节进度保存失败') }
  finally { savingProgress.value.delete(item) }
}
function openCreatePlan() { planTitle.value = '本周学习计划'; planTaskText.value = ''; planDialog.value = true }
async function createPlan() {
  if (savingPlan.value) return
  if (planTitleError.value) return planTitleInput.value?.focus()
  if (planTaskError.value) return planTaskInput.value?.focus()
  const title = planTitle.value.trim()
  const tasks = planTasks.value.map(value => ({ title: value, source_type: 'plan' }))
  savingPlan.value = true
  try {
    const { data } = await learningApi.createPlan({ title, tasks })
    const createdTasks = (data.tasks ?? []) as LearningTask[]
    summary.value.plans.unshift({ ...data, tasks: createdTasks })
    for (const created of createdTasks) syncTaskInState(created)
    planDialog.value = false
    ElMessage.success('学习计划已创建')
  }
  catch { ElMessage.error('计划创建失败，请重试') }
  finally { savingPlan.value = false }
}
async function togglePlan(plan: LearningPlan) {
  if (openPlanId.value === plan.id) { openPlanId.value = ''; return }
  openPlanId.value = plan.id
  try { const { data } = await learningApi.getPlan(plan.id); Object.assign(plan, data) }
  catch { ElMessage.error('计划任务加载失败，请重试'); openPlanId.value = '' }
}
function editTask(task: LearningTask) { editingTask.value = task; targetPlan.value = null; taskTitle.value = task.title; taskDue.value = localDateForInput(task.due_at); taskDialog.value = true }
function addTask(plan: LearningPlan) { editingTask.value = null; targetPlan.value = plan; taskTitle.value = ''; taskDue.value = ''; taskDialog.value = true }
async function saveTask() {
  if (savingTask.value === 'dialog') return
  if (taskTitleError.value) return taskTitleInput.value?.focus()
  const title = taskTitle.value.trim()
  savingTask.value = 'dialog'
  try {
    if (editingTask.value) {
      const { data } = await learningApi.updateTask(editingTask.value.id, { title, due_at: taskDue.value || null })
      Object.assign(editingTask.value, data)
      syncTaskInState(data)
    } else if (targetPlan.value) {
      const { data } = await learningApi.createTask({ title, due_at: taskDue.value || null, source_type: 'manual', plan_id: targetPlan.value.id })
      targetPlan.value.tasks = [...(targetPlan.value.tasks || []), data]
      syncTaskInState(data)
    }
    taskDialog.value = false; ElMessage.success('任务已保存')
  } catch { ElMessage.error('任务保存失败，请重试') }
  finally { savingTask.value = '' }
}
async function completeTask(task: LearningTask) {
  savingTask.value = task.id
  try { const { data } = await learningApi.updateTask(task.id, { status: 'completed' }); Object.assign(task, data); syncTaskInState(data); ElMessage.success('任务已完成') }
  catch { ElMessage.error('任务更新失败') }
  finally { savingTask.value = '' }
}
async function moveTask(plan: LearningPlan, index: number, direction: number) {
  const next = index + direction
  const tasks = [...(plan.tasks || [])]
  if (next < 0 || next >= tasks.length) return
  ;[tasks[index], tasks[next]] = [tasks[next], tasks[index]]
  plan.tasks = tasks
  try { await Promise.all(tasks.map((task, position) => learningApi.updateTask(task.id, { position }))) }
  catch { ElMessage.error('任务顺序保存失败，请重试'); await togglePlan(plan); await togglePlan(plan) }
}
function planSchedule(plan: LearningPlan) {
  const start = plan.start_date || plan.starts_on
  const end = plan.end_date || plan.ends_on
  if (start && end) return start + ' 至 ' + end
  return start ? start + ' 开始' : end ? end + ' 截止' : '未设置日期'
}
function taskStatus(status: string) { return ({ active: '进行中', archived: '已归档', pending: '待开始', in_progress: '进行中', completed: '已完成', cancelled: '已取消' } as Record<string, string>)[status] || status }
function formatDate(value: string) { const date = new Date(value); return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString('zh-CN') }
function localDateForInput(value?: string | null) {
  if (!value) return ''
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value.slice(0, 10)
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}
function openDraft(draft: RetestDraft) { draftPreview.value = draft; retest.value = null; retestDialog.value = true }
async function previewRetest(task: LearningTask) {
  retestLoading.value = true; retestDialog.value = true; draftPreview.value = null
  try {
    const { data } = await learningApi.createRetestFromTask(task.id)
    draftPreview.value = data
    summary.value.retests = [data, ...summary.value.retests.filter(item => item.id !== data.id)]
  }
  catch (error: unknown) {
    retestDialog.value = false
    const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response
    const detail = typeof response?.data?.detail === 'string' ? response.data.detail : ''
    if (response?.status === 409) ElMessage.warning(detail || '该考试没有可用于复测的客观题，请从其他考试薄弱点发起。')
    else ElMessage.error('复测题目加载失败，请重试')
  }
  finally { retestLoading.value = false }
}
async function confirmDraft() {
  if (!draftPreview.value) return
  const draftId = draftPreview.value.id
  confirming.value = true
  try {
    const draftTitle = draftPreview.value.title
    const { data } = await learningApi.confirmRetest(draftId)
    draftPreview.value = null
    retest.value = data
    answers.value = Object.fromEntries(data.questions.map(question => [question.question_id, '']))
    summary.value.retests = [{ ...data, title: draftTitle }, ...summary.value.retests.filter(item => item.id !== draftId && item.id !== data.id)]
    ElMessage.success('复测已创建，请完成作答')
  }
  catch { ElMessage.error('复测创建失败，请重试') }
  finally { confirming.value = false }
}
async function openRetest(id: string) {
  retestDialog.value = true; retestLoading.value = true; draftPreview.value = null
  try { retest.value = (await learningApi.getRetest(id)).data; answers.value = Object.fromEntries((retest.value.questions || []).map(question => [question.question_id, ''])) }
  catch { retestDialog.value = false; ElMessage.error('复测记录加载失败，请重试') }
  finally { retestLoading.value = false }
}
const answersComplete = computed(() => !!retest.value?.questions?.length
  && retest.value.questions.every(question => answers.value[question.question_id]?.trim()))
async function submitAnswers() {
  if (!retest.value || !answersComplete.value || submittingAnswers.value) return
  const payload = retest.value.questions.map(question => ({ question_id: question.question_id, answer: (answers.value[question.question_id] || '').trim() }))
  submittingAnswers.value = true
  try { retest.value = (await learningApi.submitRetest(retest.value.id, payload)).data; summary.value.retests = summary.value.retests.map(item => item.id === retest.value?.id ? { ...item, status: 'completed' } : item); ElMessage.success('复测已完成并评分') }
  catch { ElMessage.error('提交失败，答案仍保留在当前页面，请重试') }
  finally { submittingAnswers.value = false }
}
function clearRetestState() { draftPreview.value = null; retest.value = null; answers.value = {} }
onMounted(load)
</script>

<style scoped>
.heading .el-button,.task-actions .el-button,.plan-heading .el-button{min-height:36px}
.learning-page{max-width:1100px;margin:0 auto}.page-intro,.heading,.plan-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.page-intro{margin-bottom:20px}.page-intro h1{margin:0}.page-intro p,.hint,.heading span,small{color:var(--edu-muted)}.card{padding:20px;margin-bottom:16px;border:1px solid var(--edu-border);border-radius:18px;background:var(--edu-surface)}.card h2{margin:0;font-size:18px}.row-list,.plan-list,.plan-tasks{display:grid;gap:9px;margin-top:14px}.row-list>article,.plan-card,.task-row{padding:12px;border:1px solid var(--edu-border);border-radius:12px}.row-list>article,.task-row{display:flex;align-items:center;justify-content:space-between;gap:12px}
.course-progress h3,.plan-card,.row-list>article,.question-prompt{overflow-wrap:anywhere;min-width:0}
.progress-copy{min-width:0;flex:1 1 auto;overflow-wrap:anywhere}
.progress-select{width:128px;flex:none;min-height:44px;padding:0 10px;border:1px solid var(--edu-border);border-radius:8px;background:var(--edu-surface);color:var(--edu-ink);font:inherit}
.progress-select:focus-visible{outline:2px solid var(--edu-accent);outline-offset:2px}
.course-progress + .course-progress{margin-top:18px}
.course-progress h3{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline;font-size:15px;margin:8px 0}
.course-progress h3 small{color:var(--edu-muted);font-weight:400}
.learning-page :deep(.el-form-item__error){position:static;line-height:1.4}
.row-list small,.plan-heading small,.task-row small{display:block;margin-top:5px;font-size:12px}.plan-heading{align-items:flex-start}.task-copy{min-width:0}.task-actions{display:flex;align-items:center;flex-wrap:wrap;justify-content:flex-end;gap:6px}.task-actions .el-button+.el-button{margin-left:0}
.task-actions a{display:inline-flex;align-items:center;min-height:34px;padding:0 10px;border-radius:8px;background:var(--edu-soft);color:var(--edu-accent);font-size:13px;font-weight:600;text-decoration:none}
.task-actions a:hover{filter:brightness(.97)}.hint{line-height:1.6}.loading{text-align:center;padding:28px;color:var(--edu-muted)}.question-list{display:grid;gap:10px;padding-left:24px}.question-list li{padding:12px;border:1px solid var(--edu-border);border-radius:10px}.question-list p,.answer-feedback p{margin:7px 0;line-height:1.6;white-space:pre-wrap}.question-prompt{margin-bottom:8px;line-height:1.6;white-space:pre-wrap}.score-line{margin:14px 0;font-weight:650}.answer-feedback{padding:10px 0;border-bottom:1px solid var(--edu-border)}
.practice-questions{margin-top:7px;font-size:12px}.practice-questions summary{min-height:32px;cursor:pointer;color:var(--edu-accent)}.practice-questions ol{padding-left:20px;line-height:1.55}
@media(max-width:600px){.page-intro,.heading,.plan-heading{align-items:flex-start;flex-direction:column}.row-list>article,.task-row{align-items:flex-start;flex-direction:column}.progress-select{width:100%}.task-actions{justify-content:flex-start}}
</style>
