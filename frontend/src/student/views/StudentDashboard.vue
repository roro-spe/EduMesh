<template>
  <div class="dashboard">
    <section class="welcome" aria-labelledby="dashboard-heading">
      <img class="welcome-campus" src="@/assets/campus.svg" alt="" />
      <div class="welcome-text">
        <h1 id="dashboard-heading">{{ greeting }}{{ displayName ? '，' + displayName : '' }}</h1>
        <p class="welcome-copy">我是你的 AI 助教，今天想一起解决什么问题？</p>
      </div>
      <img class="welcome-tutor" src="@/assets/ai-tutor.svg" alt="" />
      <form class="ask-form" @submit.prevent="sendQuestion">
        <el-icon class="ask-spark" aria-hidden="true"><MagicStick /></el-icon>
        <textarea ref="questionInput" v-model="question" maxlength="2000" aria-label="输入问题" :placeholder="questionPlaceholder" @keydown="onQuestionKey" />
        <button type="submit" aria-label="发送问题" :disabled="sending || !question.trim()"><el-icon aria-hidden="true"><Top /></el-icon></button>
      </form>
    </section>

    <section v-if="availablePapers.length" class="dashboard-section continue-card" aria-labelledby="available-paper-heading">
      <div class="recent-copy">
        <h2 id="available-paper-heading">老师发布的试卷</h2>
        <div class="paper-chips"><RouterLink v-for="paper in availablePapers" :key="paper.id" class="paper-chip" :to="{ name: 'exam', query: { exam_id: paper.id } }">{{ paper.title }}</RouterLink></div>

      </div>
      <RouterLink :to="{ name: 'exam' }" class="continue-action">查看全部</RouterLink>
    </section>

    <section v-if="nextTask" class="dashboard-section continue-card" aria-labelledby="continue-heading">
      <div class="recent-copy">
        <h2 id="continue-heading">{{ nextTask.needsRestart ? '重新练习' : '继续上次学习' }}</h2>
        <strong>{{ nextTask.title || nextTask.kind }}</strong>
        <small>{{ nextTask.kind }} · {{ nextTask.status }}</small>
      </div>
      <RouterLink :to="nextTask.to" class="continue-action">{{ nextTask.action }}</RouterLink>
    </section>

    <section v-if="learningTasks.length || learningError" class="dashboard-section continue-card" aria-labelledby="learning-todo-heading">
      <div class="recent-copy">
        <h2 id="learning-todo-heading">学习待办</h2>
        <span v-if="learningError">待办暂时无法加载 <button type="button" @click="loadLearningTasks">重试</button></span>
        <RouterLink v-for="task in learningTasks" :key="task.id" :to="{ name: 'learning' }">{{ task.title }}</RouterLink>
        <span v-if="!learningError && !learningTasks.length">当前没有待完成的学习任务。</span>
      </div>
      <RouterLink :to="{ name: 'learning' }" class="continue-action">查看计划</RouterLink>
    </section>

    <section class="dashboard-section" aria-labelledby="agent-heading">
      <h2 id="agent-heading">学习与成长</h2>
      <div class="tool-grid">
        <RouterLink v-for="tool in tools" :key="tool.route" :to="tool.route" class="tool-link">
          <span class="tool-icon" :class="tool.color" aria-hidden="true">
            <img v-if="tool.image" :src="tool.image" alt="" />
            <el-icon v-else :size="26"><component :is="tool.icon" /></el-icon>
          </span>
          <h3>{{ tool.title }}</h3>
          <p>{{ tool.description }}</p>
          <span class="tool-action">{{ tool.action }} <el-icon aria-hidden="true"><ArrowRight /></el-icon></span>
        </RouterLink>
      </div>
    </section>
    <div class="dashboard-lower">
    <section class="recent" aria-labelledby="recent-heading">
      <h2 id="recent-heading">最近学习</h2>
      <div v-for="source in failedSources" :key="source" class="recent-error">{{ sourceLabels[source] }}加载失败 <button type="button" @click="loadSource(source)">重试</button></div>
      <div v-if="loadingSources.length" role="status"><el-skeleton :rows="3" animated /></div>
      <p v-else-if="!recent.length && !failedSources.length">还没有学习记录，选择上方入口开始吧。</p>
      <RouterLink v-for="item in recent" :key="item.key" :to="item.to" class="recent-row"><span class="recent-icon" :class="item.key[0]"><img :src="recentIcon(item.key)" alt="" /></span><span class="recent-copy"><strong>{{ item.title || item.kind }}</strong><small>{{ item.kind }} · {{ item.status }}</small></span><span class="recent-date">{{ formatDate(item.date) }}</span><span class="recent-action">{{ item.action }} ›</span></RouterLink>
    </section>
    <section class="inspiration" aria-labelledby="inspiration-heading">
      <h2 id="inspiration-heading">提问灵感</h2>
      <button v-for="idea in ideas" :key="idea" type="button" @click="chooseIdea(idea)">{{ idea }}</button>
    </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ArrowRight, Compass, MagicStick, Top } from '@element-plus/icons-vue'
import courseIcon from '@/assets/tool-course.svg'
import examIcon from '@/assets/tool-exam.svg'
import resumeIcon from '@/assets/tool-resume.svg'
import interviewIcon from '@/assets/tool-interview.svg'
import { useAuthStore } from '@/stores/auth'
import { useStudentProfileStore } from '@/stores/studentProfile'
import { friendlyName } from '@/utils/format'
import { interviewNeedsRestart } from '@/student/utils/interviewSession'
import { resumeReviewAction } from '@/student/utils/resumeReview'
import { ref, computed, nextTick, onMounted, onUnmounted, watch } from 'vue'
import { examApi, type CatalogPaper } from '@/student/api/exam'
import { resumeApi } from '@/student/api/resume'
import { interviewApi } from '@/student/api/interview'
import { useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { setPendingMessage, clearPendingMessage } from '@/stores/pendingMessage'
import { learningApi, type LearningTask } from '@/api/learning'

const auth = useAuthStore()
const profileStore = useStudentProfileStore()
const availablePapers = ref<CatalogPaper[]>([])
const learningTasks = ref<LearningTask[]>([])
const learningError = ref(false)
const displayName = computed(() => {
  if (profileStore.nickname) return profileStore.nickname
  const name = friendlyName(auth.user?.username)
  return /^(?:student|user)[-_. ]?\d+$|^\d+$/i.test(name) ? '' : name
})
const hour = new Date().getHours()
const greeting = hour < 6 || hour >= 18 ? '晚上好' : hour < 12 ? '早上好' : '下午好'
const router = useRouter()
const question = ref('')
const questionInput = ref<HTMLTextAreaElement>()
const HOME_MAX_HEIGHT = 160
const narrowScreen = ref(false)
let narrowQuery: MediaQueryList | undefined
const questionPlaceholder = computed(() => narrowScreen.value
  ? '输入你的问题…'
  : '输入课程问题，或告诉我你的学习目标…')
function syncNarrowScreen(event?: MediaQueryListEvent) {
  narrowScreen.value = event ? event.matches : Boolean(narrowQuery?.matches)
  void nextTick(resizeQuestion)
}
function resizeQuestion() {
  const el = questionInput.value
  if (!el) return
  el.style.height = '0px'
  const next = Math.min(Math.max(el.scrollHeight, 44), HOME_MAX_HEIGHT)
  el.style.height = `${next}px`
  el.style.overflowY = el.scrollHeight > HOME_MAX_HEIGHT ? 'auto' : 'hidden'
}
watch(question, () => nextTick(resizeQuestion))
onMounted(() => {
  void profileStore.ensureLoaded()
  resizeQuestion()
  // 窄屏下缩短占位文案，避免长占位文字在自适应高度的输入框内被裁切
  narrowQuery = window.matchMedia('(max-width: 760px)')
  syncNarrowScreen()
  narrowQuery.addEventListener?.('change', syncNarrowScreen)
})
onUnmounted(() => {
  narrowQuery?.removeEventListener?.('change', syncNarrowScreen)
})
const sending = ref(false)
type Source = 'exam' | 'resume' | 'interview'
type Recent = { key: string; title: string; kind: string; status: string; date: string; to: string; action: string; unfinished?: boolean; needsRestart?: boolean }
const sourceLabels: Record<Source, string> = { exam: '答卷记录', resume: '简历记录', interview: '面试记录' }
const records = ref<Record<Source, Recent[]>>({ exam: [], resume: [], interview: [] })
const failedSources = ref<Source[]>([])
const loadingSources = ref<Source[]>([])
function timestamp(value: string | null | undefined) {
  if (!value) return Number.NEGATIVE_INFINITY
  const time = Date.parse(value)
  return Number.isNaN(time) ? Number.NEGATIVE_INFINITY : time
}
const rankedRecords = computed(() => Object.values(records.value).flat().sort((a, b) => timestamp(b.date) - timestamp(a.date)))
const nextTask = computed(() => rankedRecords.value.find(item => item.unfinished))
const recent = computed(() => rankedRecords.value.slice(0, 3))
const recentDateFormat = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'numeric', day: 'numeric' })
function formatDate(value: string | null | undefined) {
  const time = timestamp(value)
  return Number.isFinite(time) ? recentDateFormat.format(time) : ''
}
function recentIcon(key: string) { return key.startsWith('e') ? examIcon : key.startsWith('r') ? resumeIcon : interviewIcon }
async function loadSource(source: Source) {
  if (loadingSources.value.includes(source)) return
  loadingSources.value.push(source)
  failedSources.value = failedSources.value.filter(x => x !== source)
  try {
    if (source === 'exam') {
      const { data } = await examApi.listMySubmissions()
      const statuses: Record<string, string> = { published: '成绩已发布', pending_review: '待教师复核', reviewed: '成绩待发布', ai_processing: 'AI 批改中', submitted: '可重新提交' }
      records.value.exam = data.items.map(item => ({
        key: 'e' + item.submission_id, title: item.exam_title, kind: '答卷与成绩',
        status: statuses[item.status] || '状态待确认', date: item.submitted_at,
        to: item.status === 'submitted' ? '/exam?exam_id=' + encodeURIComponent(item.exam_id) : '/exam/' + item.submission_id,
        action: ({ published: '查看成绩', submitted: '重新提交' } as Record<string, string>)[item.status] || '查看进度',
        unfinished: ['submitted', 'ai_processing', 'pending_review', 'reviewed'].includes(item.status),
      }))
    }
    if (source === 'resume') {
      const { data } = await resumeApi.listReviews()
      const statuses: Record<string, string> = { done: '已完成', failed: '审查失败', processing: '审查中' }
      records.value.resume = data.items.map(item => ({
        key: 'r' + item.review_id, title: '简历审查报告', kind: '简历审查',
        status: statuses[item.status] || '状态待确认', date: item.created_at,
        to: '/resume/' + item.review_id, action: resumeReviewAction(item.status),
        unfinished: item.status === 'processing',
      }))
    }
    if (source === 'interview') {
      const { data } = await interviewApi.listSessions()
      const statuses: Record<string, string> = { finished: '已完成', in_progress: '进行中' }
      const userId = auth.user?.userId
      records.value.interview = data.items.map(item => {
        const needsRestart = interviewNeedsRestart(item, userId)
        return {
          key: 'i' + item.session_id, title: item.target_position, kind: '模拟面试',
          status: needsRestart ? '需重新开始' : statuses[item.status] || '状态待确认',
          date: item.finished_at || item.created_at,
          to: needsRestart ? '/interview?position=' + encodeURIComponent(item.target_position) : '/interview/' + item.session_id,
          action: needsRestart ? '重新开始' : item.status === 'in_progress' ? '继续面试' : '查看详情',
          unfinished: item.status === 'in_progress',
          needsRestart,
        }
      })
    }
  } catch { failedSources.value.push(source) } finally { loadingSources.value = loadingSources.value.filter(x => x !== source) }
}
onMounted(() => {
  (['exam', 'resume', 'interview'] as Source[]).forEach(loadSource)
  void loadLearningTasks()
  const userId = auth.user?.userId
  void examApi.catalog().then(({ data }) => {
    if (auth.user?.userId === userId) availablePapers.value = data.items.slice(0, 3)
  }).catch(() => {})
})
async function loadLearningTasks() {
  learningError.value = false
  try {
    const { data } = await learningApi.summary()
    learningTasks.value = data.tasks.filter(task => task.status !== 'completed' && task.status !== 'cancelled').slice(0, 4)
  } catch { learningError.value = true }
}
const ideas = ['LoRA 微调时，哪些参数会更新？', '如何复习 Python 装饰器？', '怎么介绍简历中的项目经历？']
async function chooseIdea(idea: string) {
  if (question.value.trim()) {
    try { await ElMessageBox.confirm('替换当前输入的问题？', '提问灵感') } catch { return }
  }
  question.value = idea
  questionInput.value?.focus()
}
function onQuestionKey(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); void sendQuestion() }
}
async function sendQuestion() {
  const value = question.value.trim()
  if (!value || sending.value || !auth.user?.userId) return
  sending.value = true
  setPendingMessage(String(auth.user.userId), value)
  try {
    const failure = await router.push('/chat')
    if (failure) clearPendingMessage()
    else question.value = ''
  } catch { clearPendingMessage() } finally { sending.value = false }
}
const tools = [
  { image: courseIcon, route: '/courses', title: '课程', description: '浏览已导入的课程，选择讲义范围后开始问答。', action: '查看课程', color: 'blue' },
  { icon: Compass, route: '/learning', title: '学习中心', description: '查看章节进度、学习计划与薄弱点复测。', action: '进入学习中心', color: 'mint-badge' },
  { image: examIcon, route: '/exam', title: '答卷与成绩', description: '提交 Word 答卷，跟踪教师复核，查看逐题反馈。', action: '提交答卷', color: 'amber' },
  { image: resumeIcon, route: '/resume', title: '简历审查', description: '上传 PDF 简历，查看六维评分和具体修改建议。', action: '上传简历', color: 'mint' },
  { image: interviewIcon, route: '/interview', title: '模拟面试', description: '选择目标岗位，可关联简历，完成多轮练习并获取报告。', action: '开始面试', color: 'lavender' },
]

</script>

<style scoped>
.ask-form { display: flex; align-items: flex-end; gap: 8px; width: min(540px, 100%); padding: 8px 10px 8px 12px; background: white; border: 1px solid #8b96ff; border-radius: 16px; box-shadow: 0 5px 22px #6550f42b; transition: border-color .15s, box-shadow .15s; }
.ask-form:focus-within { border-color: var(--edu-accent); box-shadow: 0 0 0 4px rgba(52, 92, 222, .12), 0 5px 22px #6550f426; }
.ask-form textarea { min-height: 44px; max-height: 160px; box-sizing: border-box; flex: 1; min-width: 0; border: 0; resize: none; outline: none; background: transparent; font: inherit; line-height: 1.55; padding: 10px 4px; color: var(--edu-ink); }
.ask-form textarea::placeholder { color: var(--edu-muted); }
.ask-spark { align-self: flex-start; flex: none; margin: 10px 4px 0; color: #4d63f1; font-size: 24px; }
.ask-form button { display: grid; place-items: center; flex: none; align-self: flex-end; width: 48px; height: 48px; min-height: 48px; box-sizing: border-box; border: 0; border-radius: 10px; color: white; background: var(--edu-gradient); cursor: pointer; font-size: 24px; transition: filter .15s; }
.ask-form button:hover:not(:disabled) { filter: brightness(.94); }
.ask-form button:disabled { background: #c5d0e6; opacity: 1; cursor: not-allowed; }
.dashboard-lower { display: grid; grid-template-columns: 1.6fr 1fr; gap: 20px; margin-top: 28px; }
.recent { min-width: 0; padding: 22px; border: 1px solid #e0e8f7; border-radius: 18px; background: white; }
.recent h2 { margin: 0 0 14px; font-size: 19px; }
.recent-row { overflow-wrap: anywhere; display: grid; grid-template-columns: 42px minmax(0,1fr) auto auto; align-items: center; gap: 12px; padding: 14px 0; border-top: 1px solid #e0e8f7; color: #345cde; text-decoration: none; }
.recent-icon { display: grid; place-items: center; width: 40px; height: 40px; border-radius: 12px; background: #fff4e1; }
.recent-icon.r { background: #e4fbf6; } .recent-icon.i { background: #f2eeff; }
.recent-icon img { width: 34px; height: 34px; object-fit: contain; }
.recent-date { color: #5b6d88; font-size: 13px; } .recent-action { white-space: nowrap; font-weight: 650; font-size: 13px; }
.recent-row strong { color: #12254b; }
.recent-row small { display: block; color: #5b6d88; margin-top: 4px; }
.recent-error { color: var(--edu-danger); }
.recent-error button { min-height: 44px; min-width: 44px; border: 0; background: transparent; color: var(--edu-accent); text-decoration: underline; cursor: pointer; }
.inspiration { display: flex; flex-direction: column; align-items: stretch; gap: 10px; padding: 22px; border-radius: 18px; background: #e9efff; }
.inspiration h2 { margin: 0 0 4px; font-size: 19px; }
.inspiration button { border: 1px solid #dce5f8; border-radius: 10px; padding: 10px; background: white; color: #345cde; cursor: pointer; }
.inspiration button { min-height: 44px; text-align: left; padding-inline: 14px; }
.dashboard { max-width: 1200px; margin: 0 auto; }
.welcome {
  position: relative; overflow: hidden; display: grid; grid-template-columns: minmax(0, 1fr) minmax(92px, 16%); gap: 12px;
  padding: clamp(16px, 3vw, 32px); border-radius: 20px;
  color: #12254b; background: linear-gradient(115deg, #edf0ff, #b7e5ff 70%, #d9ddff);
}
.welcome-campus { position: absolute; right: 0; bottom: 0; width: 38%; opacity: .5; pointer-events: none; }
.welcome-text, .ask-form, .welcome-tutor { position: relative; z-index: 1; }
.welcome-tutor { grid-column: 2; grid-row: 1 / 3; width: 125px; max-width: 100%; align-self: center; }
.ask-form { grid-column: 1; box-sizing: border-box; }
.welcome h1 { margin: 0; font-size: clamp(26px, 3vw, 34px); line-height: 1.25; overflow-wrap: anywhere; }
.welcome-copy { margin: 8px 0 0; color: var(--edu-muted); line-height: 1.55; }
.dashboard-section { margin-top: 20px; }
.dashboard-section h2 { margin: 0 0 14px; font-size: 19px; }
.continue-card { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; padding: 14px 16px; border: 1px solid #c8d8ff; border-radius: 16px; background: var(--edu-soft); }
.continue-card h2 { margin: 0 0 3px; }
.continue-card .recent-copy { display: grid; gap: 3px; flex: 1 1 120px; overflow-wrap: anywhere; min-width: 0; }
.continue-card .recent-copy small { margin: 0; }
.continue-action { display: inline-flex; align-items: center; min-height: 44px; padding: 0 12px; border-radius: 10px; color: #fff; background: var(--edu-accent); text-decoration: none; font-weight: 650; font-size: 14px; }
.tool-grid { display: grid; gap: 12px; }
.paper-chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }
.paper-chip { display: inline-flex; align-items: center; min-height: 36px; padding: 0 12px; border: 1px solid #cbd8fb; border-radius: 999px; background: #fff; color: var(--edu-accent); font-size: 13.5px; font-weight: 600; text-decoration: none; transition: background-color 150ms ease, border-color 150ms ease; }
.paper-chip:hover { background: #e3ecff; border-color: var(--edu-accent); }
.tool-grid { display: grid; gap: 12px; grid-template-columns: repeat(6, minmax(0, 1fr)); }
.tool-link:nth-child(-n+3) { grid-column: span 2; }
.tool-link:nth-child(n+4) { grid-column: span 3; }
.tool-link {
  min-width: 0; color: inherit; background: var(--edu-surface); border: 1px solid var(--edu-border);
  border-radius: 16px; text-decoration: none; transition: border-color .15s, box-shadow .15s;
}
.tool-link:hover { border-color: #94aeef; box-shadow: 0 4px 14px #345cde18; }
.tool-link { position: relative; display: flex; flex-direction: column; align-items: flex-start; min-height: 126px; box-sizing: border-box; padding: 12px 14px; overflow: hidden; }
.tool-link:active, .continue-action:active, .inspiration button:active { filter: brightness(.92); }
.tool-link:nth-child(1) { background: linear-gradient(135deg, #ebf4ff, #fff); }
.tool-link:nth-child(2) { background: linear-gradient(135deg, #e7f6f4, #fff); }
.tool-link:nth-child(3) { background: linear-gradient(135deg, #fff4e1, #fff); }
.tool-link:nth-child(4) { background: linear-gradient(135deg, #e4fbf6, #fff); }
.tool-link:nth-child(5) { background: linear-gradient(135deg, #f2eeff, #fff); }
.tool-icon { width: 46px; height: 46px; display: grid; place-items: center; flex: none; background: transparent; transition: transform 160ms ease; }
.tool-link:active .tool-icon { transform: scale(.94); }
@media (hover: hover) { .tool-link:hover:not(:active) .tool-icon { transform: translateY(-3px); } }
.tool-icon.mint, .tool-icon.amber, .tool-icon.blue, .tool-icon.lavender { background: transparent; }
.tool-icon.mint-badge { background: #d8f5ee; color: #087a79; border-radius: 13px; }
.tool-icon img { width: 100%; height: 100%; object-fit: contain; }
.mint { color: #006d5b; background: #e6f4ed; }
.amber { color: #8a5200; background: #fff1d8; }
.blue { color: #24569b; background: #e8f0fe; }
.lavender { color: #653ba2; background: #f1e9fb; }
.tool-link h3 { margin: 8px 0 6px; font-size: 18px; }
.tool-link p { margin: 0; color: var(--edu-muted); font-size: 14px; line-height: 1.65; }
.tool-action { position: absolute; top: 16px; right: 16px; font-size: 0; display: flex; align-items: center; color: var(--edu-accent); }
.tool-action .el-icon { font-size: 20px; }
@media (max-width: 1200px) {
  .tool-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .tool-link:nth-child(-n+4) { grid-column: span 1; }
  .tool-link:nth-child(5) { grid-column: 1 / -1; }
}
@media (max-width: 560px) {
  .welcome { grid-template-columns: minmax(0, 1fr) 90px; gap: 12px; padding: 20px 16px; }
  .welcome-text { min-width: 0; overflow-wrap: anywhere; }
  .welcome h1 { font-size: clamp(24px, 7vw, 30px); }
  .welcome-campus { width: 67%; opacity: .55; }
  .dashboard-lower { grid-template-columns: 1fr; }
  .welcome-tutor { grid-column: 2; grid-row: 1; width: 90px; pointer-events: none; }
  .ask-form { grid-column: 1 / -1; }
  .ask-form textarea { font-size: 16px; line-height: 1.5; }
  .ask-form textarea::placeholder { white-space: nowrap; }
  .tool-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .tool-link:nth-child(-n+4) { grid-column: span 1; }
  .tool-link:nth-child(5) { grid-column: 1 / -1; }
  .tool-link { min-height: 82px; padding: 14px 12px; flex-direction: row; align-items: center; gap: 8px; }
  .tool-icon { width: 36px; height: 36px; }
  .tool-link h3 { font-size: 15px; margin: 0; }
  .tool-link p, .tool-action { display: none; }
  .recent-row { grid-template-columns: 40px minmax(0,1fr) auto; }
  .recent-date { display: none; }
}
@media (prefers-reduced-motion: reduce) {
  .tool-link, .tool-icon { transition: none; }
  .tool-link:active .tool-icon, .tool-link:hover:not(:active) .tool-icon { transform: none; }
}
</style>


