<template>
  <div class="interview-chat">
    <!-- 阶段进度条 -->
    <el-card v-if="!restoring && !isFinished && !unavailable && !sessionError" class="stage-card" shadow="never">
      <StageProgressBar :current="currentStage" />
    </el-card>

    <!-- 报告（面试结束后显示） -->
    <template v-if="isFinished && report">
      <el-card class="report-card">
        <template #header>
          <div class="report-heading">
            <div><span class="finished-badge">面试已完成</span><h1>面试报告</h1>
              <p v-if="report.target_position">{{ report.target_position }}</p>
              <p v-if="report.resume_version_id" class="report-version">关联简历版本：{{ resumeVersionLabel }}</p></div>
            <div class="report-heading-actions">
              <el-button v-if="report.resume_version_id" :loading="draftLoading" @click="prepareResumeDraft">生成简历修改稿</el-button>
              <el-button type="primary" @click="restartInterview(report.target_position)">同岗位再练</el-button>
            </div>
          </div>
        </template>

        <el-alert
          v-if="!isEvaluated"
          title="本次面试未评分"
          :description="report.message || '本次面试缺少有效作答，无法评估。'"
          type="info"
          :closable="false"
          show-icon
        />
        <template v-else>
        <div class="report-overview">
          <div class="report-score-block">
            <ScoreChart v-if="overallPoints.length" kind="ring" :points="overallPoints" />
            <div class="overall-score">{{ report.overall_score }}</div>
            <div class="score-label">综合评分（满分 100）</div>

          </div>
          <section class="report-comment" aria-label="面试评分依据">
            <strong>评分依据</strong>
            <p>{{ report.overall_comment || '暂无综合评语。' }}</p>
          </section>
        </div>

        <div class="report-tips">
          <section class="report-tip report-tip-good" aria-labelledby="report-strength-title">
            <div id="report-strength-title" class="report-section-title">优势</div>
            <ul v-if="report.strengths?.length" class="report-list">
              <li v-for="(s, i) in report.strengths" :key="i">{{ s }}</li>
            </ul>
            <p v-else class="report-muted">暂无记录到的优势项。</p>
          </section>
          <section class="report-tip report-tip-improve" aria-labelledby="report-improve-title">
            <div id="report-improve-title" class="report-section-title">待提升</div>
            <ul v-if="report.improvements?.length" class="report-list">
              <li v-for="(s, i) in report.improvements" :key="i">{{ s }}</li>
            </ul>
            <p v-else class="report-muted">暂无待提升项。</p>
          </section>
        </div>

        <div class="report-split">
          <section aria-labelledby="report-topics-title">
            <div id="report-topics-title" class="report-section-title">建议学习方向</div>
            <div v-if="report.recommended_topics?.length" class="topic-list">
              <button
                v-for="(t, i) in report.recommended_topics"
                :key="i"
                type="button"
                class="topic-item"
                :disabled="creatingTask === t"
                @click="addStudyTask(t)"
              >
                <span class="topic-text">{{ t }}</span>
                <span class="topic-action">加入学习任务</span>
              </button>
            </div>
            <p v-else class="report-muted">暂无建议学习方向。</p>
          </section>
          <section aria-labelledby="report-next-title">
            <div id="report-next-title" class="report-section-title">下一步建议</div>
            <div class="report-advice">{{ report.next_step_advice || '暂无' }}</div>
          </section>
        </div>

        <el-divider class="report-divider" />
        <h2 class="report-section-title">各维度评分与依据</h2>
        <template v-if="scorePoints.length">
          <ScoreChart kind="bar" :points="scorePoints" />
          <ol class="chart-key">
            <li v-for="point in scorePoints" :key="point.label">{{ point.label }} <strong>{{ point.value }} 分</strong></li>
          </ol>
        </template>
        <p v-else class="report-muted">暂无维度评分。</p>
        <div class="dim-grid">
          <el-card shadow="never" class="dim-card" v-for="dim in report.dimensions" :key="dim.dimension">
            <div class="dim-row">
              <span class="dim-name">{{ dim.dimension }}</span>
              <span v-if="!validScore(dim.score)" class="dim-unscored">未评估</span>
              <span v-else class="dim-score">{{ dim.score }}</span>
            </div>
            <el-progress
              v-if="validScore(dim.score)"
              :percentage="dim.score"
              :show-text="false"
              :stroke-width="6"
              style="margin-top: 6px"
            />
            <div class="dim-comment">{{ dim.comment || '暂无该维度评语。' }}</div>
          </el-card>
        </div>

        </template>
        <div class="report-back">
          <el-button @click="router.push('/interview')">返回列表</el-button>
        </div>
      </el-card>
      <el-dialog v-model="resumeDraftDialog" title="保存面试建议修改稿" width="min(680px, 94vw)" :close-on-click-modal="false">
        <p v-if="resumeDraft?.suggestions.length" class="draft-suggestions"><strong>面试建议</strong><ul><li v-for="(item, index) in resumeDraft.suggestions" :key="index">{{ item }}</li></ul></p>
        <el-form label-position="top"><el-form-item label="新版本名称"><el-input v-model="resumeDraftForm.name" maxlength="200" /></el-form-item><el-form-item label="简历内容"><el-input v-model="resumeDraftForm.content" type="textarea" :rows="12" maxlength="200000" show-word-limit /></el-form-item></el-form>
        <template #footer><el-button @click="resumeDraftDialog=false">取消</el-button><el-button type="primary" :loading="savingResumeDraft" @click="saveResumeDraft">保存为新版本</el-button></template>
      </el-dialog>
    </template>

    <!-- 聊天区（面试进行中） -->
    <el-card v-else-if="unavailable" class="recovery-card">
      <h1>这场面试无法继续</h1>
      <p>无法恢复原对话。你可以重新开始一场练习。</p>
      <p v-if="restartPosition">目标岗位：{{ restartPosition }}</p>
      <el-button type="primary" :loading="findingPosition" @click="restartInterview(restartPosition)">重新开始</el-button>
      <el-button @click="router.push('/interview')">返回面试列表</el-button>
    </el-card>
    <el-card v-else-if="restoring || sessionError || reportError" class="recovery-card">
      <p v-if="restoring" role="status">正在恢复面试记录…</p>
      <template v-else-if="reportError">
        <p role="alert">面试已结束，但报告加载失败。</p>
        <el-button @click="loadReport">重试加载报告</el-button>
        <el-button @click="router.push('/interview')">返回面试列表</el-button>
      </template>
      <template v-else>
        <p role="alert">{{ sessionError }}</p>
        <el-button @click="loadSession">重试</el-button>
        <el-button @click="router.push('/interview')">返回面试列表</el-button>
      </template>
    </el-card>
    <template v-else>
      <el-card class="chat-card">
        <div class="chat-messages" ref="messagesEl" @scroll.passive="trackScroll">
          <ChatBubble
            v-for="(msg, i) in messages"
            :key="i"
            :role="msg.role"
          >
            <MarkdownRenderer :content="msg.content" />
          </ChatBubble>
          <!-- 流式输出时显示光标动画，同步等待时显示"思考中" -->
          <ChatBubble v-if="loading && !streamingReply" role="assistant">
            <span class="thinking-indicator"><span class="thinking-dot" aria-hidden="true" />思考中...</span>
          </ChatBubble>
        </div>

        <div class="chat-input-area">
          <el-input
            v-model="inputText"
            type="textarea"
            :rows="3"
            placeholder="输入你的回答，Ctrl+Enter 发送"
            resize="none"
            :disabled="loading || isFinished"
            @keydown="onInputKeydown"
          />

          <div class="input-actions">
            <!-- 左侧：轮次 -->
            <div style="display: flex; align-items: center; gap: 12px">
              <span style="font-size: 12px; color: var(--edu-muted)">第 {{ totalTurns }} 轮</span>
            </div>

            <!-- 右侧：结束 + 发送 -->
            <div style="display: flex; gap: 8px; align-items: center">
              <el-button
                type="danger"
                plain
                size="small"
                :disabled="loading || isFinished || ending"
                @click="endInterview"
              >
                结束面试
              </el-button>
              <el-button
                type="primary"
                :loading="loading"
                :disabled="!inputText.trim() || isFinished"
                @click="sendMessage"
              >
                发送
              </el-button>
            </div>
          </div>
        </div>
      </el-card>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, ref, nextTick, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import ChatBubble from '@/components/chat/ChatBubble.vue'
import MarkdownRenderer from '@/components/chat/MarkdownRenderer.vue'
import StageProgressBar from '@/student/components/interview/StageProgressBar.vue'
import { interviewApi, type InterviewReport } from '@/student/api/interview'
import { resumeApi, type ResumeDraft, type ResumeVersion } from '@/student/api/resume'
import { useAuthStore } from '@/stores/auth'

interface Message { role: 'user' | 'assistant'; content: string }

const ScoreChart = defineAsyncComponent(() => import('@/components/shared/ScoreChart.vue'))
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const sessionId = route.params.sessionId as string

// ── 聊天状态 ──────────────────────────────────────────────────
const messages = ref<Message[]>([])
const inputText = ref('')
const loading = ref(false)
const ending = ref(false)
const streamingReply = ref(false)  // 流式输出进行中（区别于初始等待）
const currentStage = ref('warmup')
const totalTurns = ref(0)
const isFinished = ref(false)
const report = ref<InterviewReport | null>(null)
const resumeVersion = ref<ResumeVersion | null>(null)
const resumeVersionLabel = computed(() => resumeVersion.value ? `V${resumeVersion.value.version_no} · ${resumeVersion.value.name}` : (report.value?.resume_version_id ? `#${report.value.resume_version_id.slice(0, 8)}` : ''))
const creatingTask = ref<string | null>(null)
const draftLoading = ref(false)
const savingResumeDraft = ref(false)
const resumeDraftDialog = ref(false)
const resumeDraft = ref<ResumeDraft | null>(null)
const resumeDraftForm = ref({ name: '', content: '' })
const messagesEl = ref<HTMLElement>()
const restoring = ref(true)
const sessionError = ref('')
const unavailable = ref(false)
const restartPosition = ref('')
const findingPosition = ref(false)
function validScore(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100
}
const isEvaluated = computed(() => Boolean(report.value && report.value.evaluation_status !== 'not_evaluated' && validScore(report.value.overall_score)))
const overallPoints = computed(() => {
  const value = report.value?.overall_score
  return isEvaluated.value && validScore(value) ? [{ label: '综合评分', value }] : []
})
const scorePoints = computed(() => (report.value?.dimensions ?? []).flatMap(dim =>
  validScore(dim.score) ? [{ label: dim.dimension, value: dim.score }] : [],
))
function restartInterview(position: string) {
  void router.push({ path: '/interview', query: position ? { position } : {} })
}

async function markUnavailable() {
  unavailable.value = true
  const userId = auth.user?.userId
  if (userId) {
    try { sessionStorage.setItem(`edu:unavailable:${userId}:${sessionId}`, '1') } catch { /* The current page still offers restart. */ }
  }
  findingPosition.value = true
  try {
    const { data } = await interviewApi.listSessions()
    restartPosition.value = data.items.find(item => item.session_id === sessionId)?.target_position || ''
  } catch { /* An empty setup form allows manual entry. */ }
  finally { findingPosition.value = false }
}
const reportError = ref(false)
let followMessages = true


// ── 发送消息（流式） ──────────────────────────────────────────
async function sendMessage() {
  const text = inputText.value.trim()
  if (!text || loading.value || restoring.value || unavailable.value || sessionError.value || isFinished.value) return

  messages.value.push({ role: 'user', content: text })
  followMessages = true
  inputText.value = ''
  loading.value = true
  await scrollToBottom()

  // 不预插入气泡：等第一个 token 或 done 事件到来时再插入，
  // 避免与"思考中..."条件气泡同时出现导致双气泡。
  let streamBubbleIndex = -1  // -1 表示尚未插入 assistant 气泡

  return new Promise<void>((resolve) => {
    interviewApi.chatStream(sessionId, text, {
      onToken: async (chunk) => {
        // 第一个 token 到来时才插入气泡
        if (streamBubbleIndex === -1) {
          messages.value.push({ role: 'assistant', content: '' })
          streamBubbleIndex = messages.value.length - 1
          streamingReply.value = true
        }
        messages.value[streamBubbleIndex].content += chunk
        await scrollToBottom()
      },
      onDone: async (meta) => {
        streamingReply.value = false
        currentStage.value = meta.current_stage
        totalTurns.value = meta.total_turns

        if (streamBubbleIndex === -1) {
          // generate_response_node 使用 ainvoke（无 token 事件），
          // 回复内容由 done 事件的 reply 字段携带，此时才插入气泡。
          if (meta.reply) {
            messages.value.push({ role: 'assistant', content: meta.reply })
            streamBubbleIndex = messages.value.length - 1
          }
          // 若 reply 也为空（generate_report 路径），则不插入气泡
        } else if (meta.reply) {
          messages.value[streamBubbleIndex].content = meta.reply
        }

        if (meta.is_finished) {
          isFinished.value = true
          await loadSession()
        }

        loading.value = false
        await scrollToBottom()
        resolve()
      },
      onError: async (err) => {
        streamingReply.value = false
        messages.value.splice(streamBubbleIndex === -1 ? -1 : streamBubbleIndex - 1)
        inputText.value = text
        ElMessage.error(err.message || '发送失败，请重试')
        loading.value = false
        await scrollToBottom()
        resolve()
      },
    })
  })
}

async function endInterview() {
  if (ending.value || loading.value) return
  ending.value = true
  try {
    await ElMessageBox.confirm('结束后不能继续本次面试。缺少有效作答时，本次面试将不评分。', '结束面试', { confirmButtonText: '确认结束', cancelButtonText: '继续面试', type: 'warning' })
    const draft = inputText.value
    inputText.value = '结束面试'
    await sendMessage()
    if (!isFinished.value) inputText.value = draft
  } catch { /* 用户取消，保留草稿 */ }
  finally { ending.value = false }
}

async function addStudyTask(topic: string) {
  if (!report.value || creatingTask.value) return
  try {
    await ElMessageBox.confirm(`将“${topic}”加入你的学习任务，来源关联本次面试报告。`, '创建学习任务', {
      confirmButtonText: '确认创建', cancelButtonText: '返回检查', type: 'info',
    })
  } catch { return }
  creatingTask.value = topic
  try {
    await interviewApi.createLearningTaskFromReport(sessionId, topic)
    ElMessage.success('学习任务已创建')
    await router.push('/learning')
  } catch { ElMessage.error('学习任务创建失败，请重试。') }
  finally { creatingTask.value = null }
}
async function prepareResumeDraft() {
  if (!report.value || draftLoading.value) return
  draftLoading.value = true
  try {
    resumeDraft.value = (await interviewApi.draftResumeFromReport(sessionId)).data
    resumeDraftForm.value = { name: resumeDraft.value.name, content: resumeDraft.value.content }
    resumeDraftDialog.value = true
  } catch { ElMessage.error('修改稿生成失败；请确认面试报告关联已审查的简历版本。') }
  finally { draftLoading.value = false }
}
async function saveResumeDraft() {
  if (!resumeDraft.value || savingResumeDraft.value) return
  if (!resumeDraftForm.value.name.trim() || !resumeDraftForm.value.content.trim()) { ElMessage.warning('请填写版本名称和简历内容。'); return }
  savingResumeDraft.value = true
  try {
    const { data } = await resumeApi.createVersion({
      name: resumeDraftForm.value.name.trim(), content: resumeDraftForm.value.content,
      source: resumeDraft.value.source, parent_version_id: resumeDraft.value.parent_version_id,
      source_interview_session_id: resumeDraft.value.source_interview_session_id,
    })
    resumeDraftDialog.value = false
    ElMessage.success(`已保存 V${data.version_no}，原版本和面试报告均保留`)
    await router.push('/resume')
  } catch { ElMessage.error('保存修改稿失败，请重试。') }
  finally { savingResumeDraft.value = false }
}
function onInputKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229 || event.key !== 'Enter' || !event.ctrlKey) return
  event.preventDefault()
  void sendMessage()
}

async function scrollToBottom() {
  await nextTick()
  if (messagesEl.value && followMessages) {
    messagesEl.value.scrollTop = messagesEl.value.scrollHeight
  }
}
function trackScroll() {
  const el = messagesEl.value
  if (el) followMessages = el.scrollHeight - el.scrollTop - el.clientHeight < 56
}

async function loadReport() {
  restoring.value = true
  reportError.value = false
  try {
    report.value = (await interviewApi.getReport(sessionId)).data
    resumeVersion.value = null
    if (report.value.resume_version_id) {
      try { resumeVersion.value = (await resumeApi.getVersion(report.value.resume_version_id)).data } catch { /* The report still remains available. */ }
    }
  }
  catch { reportError.value = true }
  finally { restoring.value = false }
}

// ── 生命周期 ──────────────────────────────────────────────────
async function loadSession() {
  restoring.value = true
  sessionError.value = ''
  try {
    const { data } = await interviewApi.getSession(sessionId)
    messages.value = data.messages
    currentStage.value = data.current_stage
    totalTurns.value = data.total_turns
    isFinished.value = data.is_finished
    if (data.is_finished) {
      await loadReport()
    } else if (data.can_resume === false) {
      void markUnavailable()
    } else if (data.can_resume === true && auth.user?.userId) {
      try { sessionStorage.removeItem(`edu:unavailable:${auth.user.userId}:${sessionId}`) } catch { /* Storage is optional. */ }
    }
  } catch {
    sessionError.value = '面试记录加载失败，请重试。'
  } finally {
    restoring.value = false
    await scrollToBottom()
  }
}

onMounted(loadSession)

</script>

<style scoped>
.interview-chat { max-width: 1200px; margin: 0 auto; }
.chat-card { display: flex; flex-direction: column; width: min(100%, 900px); margin-left: auto; margin-right: auto; }
.chat-messages {
  height: clamp(180px, calc(100dvh - 424px), 640px);
  overflow-y: auto;
  padding: 8px 0;
}
.chat-input-area { border-top: 1px solid #f0f0f0; padding-top: 12px; margin-top: 12px; }
.input-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 8px;
}
.overall-score { font-size: clamp(36px, 6vw, 52px); font-weight: 700; color: #345cde; line-height: 1.15; }
.score-label { color: var(--edu-muted); font-size: 13px; }
.report-comment { font-size: 14px; color: #435270; line-height: 1.8; overflow-wrap: anywhere; }
.report-section-title { font-weight: 600; margin-bottom: 8px; }
.report-list { padding-left: 20px; margin: 0; font-size: 14px; line-height: 1.8; overflow-wrap: anywhere; }
.dim-card { border: 1px solid var(--edu-border); }
.dim-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.dim-name { font-size: 14px; font-weight: 600; color: var(--edu-ink); }
.dim-unscored { font-size: 13px; color: var(--edu-muted); }
.dim-score { font-size: 18px; font-weight: 700; color: var(--edu-accent); }
.dim-comment { font-size: 13px; color: var(--edu-muted); line-height: 1.65; margin-top: 6px; overflow-wrap: anywhere; }
.stage-card { margin-bottom: 12px; }
.stage-card :deep(.el-card__body) { padding: 10px 8px; }
.report-heading { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; overflow-wrap: anywhere; }
.report-heading > div { min-width: 0; }
.report-heading-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.report-version { margin-top: 4px !important; color: var(--edu-muted); font-size: 13px; }
.draft-suggestions { padding: 12px; margin: 0 0 14px; border-radius: 10px; background: #f5f7ff; color: #435270; }
.draft-suggestions ul { margin: 6px 0 0; padding-left: 20px; line-height: 1.6; }
.report-heading h1 { margin: 3px 0; font-size: clamp(21px, 3vw, 32px); }
.report-heading p { margin: 0; color: #526580; }
.finished-badge { font-size: 13px; color: #137360; font-weight: 650; }
.report-score-block .score-chart { margin: auto; }
.chart-key { display: flex; flex-wrap: wrap; gap: 6px 26px; margin: 0 0 16px; padding-left: 24px; color: #526580; overflow-wrap: anywhere; }
.recovery-card .el-button, .report-heading .el-button, .report-back .el-button, .topic-item, .input-actions .el-button { min-height: 44px; }
.recovery-card .el-button { margin: 4px 6px 4px 0; }
.report-card { margin-bottom: 16px; }
.report-card :deep(.el-card__body) { padding: clamp(18px, 2.4vw, 28px); }
.report-overview { display: grid; grid-template-columns: minmax(150px, 210px) minmax(0, 1fr); gap: 16px; align-items: center; padding: 18px 20px; margin-bottom: 16px; border: 1px solid #dce6fa; border-radius: 16px; background: linear-gradient(135deg, #f0f5ff, #fff 70%); }
.report-score-block { text-align: center; }
.report-tips { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 16px; }
.report-tip { min-width: 0; padding: 14px 16px; border: 1px solid var(--edu-border); border-radius: 14px; }
.report-tip-good { background: #f6fdfb; border-color: #d3eee7; }
.report-tip-improve { background: #fffaf2; border-color: #f3e2c3; }
.report-tip .report-list { margin: 0; }
.report-divider { margin: 18px 0 14px; }
.dim-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.dim-card { border: 1px solid var(--edu-border); border-radius: 14px; height: 100%; }
.dim-card :deep(.el-card__body) { padding: 14px 16px; }
.report-back { margin-top: 16px; }
.report-split { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 16px; }
.report-split > section { min-width: 0; }
.topic-list { display: flex; flex-wrap: wrap; gap: 8px; }
.topic-item { display: inline-flex; align-items: flex-start; gap: 6px; max-width: 100%; min-height: 36px; padding: 7px 10px; border: 1px solid var(--edu-border); border-radius: 9px; background: var(--edu-soft); color: var(--edu-ink); font-size: 13px; line-height: 1.5; text-align: left; white-space: normal; overflow-wrap: anywhere; cursor: pointer; }
.topic-item:hover { border-color: var(--edu-accent); color: var(--edu-accent); }
.topic-text { min-width: 0; overflow-wrap: anywhere; }
.topic-action { flex: none; color: var(--edu-accent); font-weight: 600; }
.report-advice { font-size: 14px; color: #595959; line-height: 1.8; overflow-wrap: anywhere; }
.report-muted { margin: 0; font-size: 13px; color: var(--edu-muted); }
.thinking-indicator { display: inline-flex; align-items: center; gap: 8px; color: var(--edu-muted); }
.thinking-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--edu-accent); animation: interview-pulse 1.1s ease-in-out infinite; }
@keyframes interview-pulse {
  0%, 100% { opacity: .35; transform: scale(.85); }
  50% { opacity: 1; transform: scale(1.1); }
}
@media (prefers-reduced-motion: reduce) { .thinking-dot { animation: none; } }
@media (max-width: 1100px) { .report-split { grid-template-columns: minmax(0, 1fr); } .dim-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 760px) {
  .report-overview { grid-template-columns: minmax(0, 1fr); text-align: center; }
  .report-comment { text-align: left; }
  .report-tips { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 600px) {
  .dim-grid { grid-template-columns: minmax(0, 1fr); }
  .chat-messages { height: 42vh; min-height: 180px; }
  .input-actions { gap: 8px; flex-wrap: wrap; }
}


</style>
