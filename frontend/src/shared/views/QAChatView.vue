
<template>
  <div ref="chatRoot" class="agent-chat qa-page" :class="{ 'keyboard-open': viewportStyle }" :style="viewportStyle">
    <aside class="agent-chat-sessions" aria-label="历史会话">
      <ChatSessionList :sessions="sessions" :current-id="currentId" :active-id="activeId"
        @create="newSession" @select="selectSession" @remove="removeSession" />
    </aside>

    <section class="agent-chat-panel" aria-labelledby="qa-heading">
      <header class="agent-chat-header">
        <div>
          <h1 id="qa-heading">课程问答</h1>
          <p class="qa-session-title" :title="current.name">{{ current.name === '新会话' ? '课程资料检索与参考来源' : current.name }}</p>
        </div>
        <div class="qa-header-actions">
          <details class="chat-help">
            <summary>帮助</summary>
            <div class="chat-help-content">
              <p>{{ courseHelp }}已提问的会话固定课程范围，换课请新建会话。</p>
              <p>可在 <RouterLink to="/courses">课程目录</RouterLink> 直接选择课程。</p>
              <p id="qa-web-search-hint">开启联网搜索后，系统可在需要时查找公开网页，回答会标明引用来源。</p>
              <slot name="help" />
              <p>通用提问与任务引导可前往 <RouterLink to="/chat">AI 助手</RouterLink>。</p>
            </div>
          </details>
          <el-button :icon="ChatDotRound" class="mobile-sessions" @click="drawerOpen = true">会话</el-button>
        </div>
      </header>
      <div class="chat-scope">
        <button type="button" class="chat-scope-toggle" :aria-expanded="courseOpen"
          aria-controls="qa-course-panel" @click="courseOpen = !courseOpen">
          <span>回答范围</span><strong>{{ scopeTitle || '通用问答' }}</strong>
          <span class="chat-scope-action">{{ courseOpen ? '收起' : current.messages.length ? '查看' : courseAction }}</span>
        </button>
        <div v-show="courseOpen" id="qa-course-panel" class="chat-course">
          <component :is="courseField" v-if="courseOpen" id="qa-course" v-model="current.courseId"
            :disabled="Boolean(current.historyStatus || current.messages.length || isCurrentActive)" />
          <el-button v-if="current.messages.length" @click="newSession">新建会话</el-button>
          <p v-if="current.messages.length || courseHint" class="chat-course-hint">{{ current.messages.length ? '换课请新建会话。' : courseHint }}</p>
        </div>
      </div>
      <ChatTranscript :key="current.id" :scope-label="scopeTitle || '通用问答'" :messages="current.messages"
        :live="isCurrentActive ? live : undefined" :progress="isCurrentActive ? progress : ''" assistant-name="课程助教"
        :saved-scroll="current.scrollTop" @scroll-position="current.scrollTop = $event">
        <template #workflow="{ workflow }"><slot name="workflow" :workflow="workflow" /></template>
        <template #empty>
          <div class="agent-chat-empty">
            <template v-if="current.historyStatus === 'failed'">
              <p role="alert">会话历史加载失败。</p>
              <el-button @click="loadHistory(current)">重试加载历史</el-button>
            </template>
            <p v-else-if="current.historyStatus" role="status">正在加载会话历史…</p>
            <template v-else>
              <p>试试这些问题，或输入你的课程问题。</p>
              <div class="agent-chat-examples">
                <button v-for="example in examples" :key="example" type="button"
                  :disabled="Boolean(current.draft.trim())" @click="useExample(example)">{{ example }}</button>
              </div>
            </template>
          </div>
        </template>
      </ChatTranscript>
      <div v-if="draftOrigin && !current.messages.length && !current.historyStatus" class="draft-origin" role="status">
        <span>来自{{ draftOrigin }}：</span>
        <span v-if="current.courseId.trim()">将按课程「{{ scopeTitle }}」范围回答。</span>
        <span v-else>未关联课程，将按通用问答范围回答。{{ draftHint }}</span>
      </div>
      <div v-if="draftConflict" class="draft-notice" role="status">
        新的学习建议尚未填入，当前输入框已有草稿。
        <el-button @click="applyQaDraft">替换草稿</el-button>
        <el-button @click="discardQaDraft">保留当前草稿</el-button>
      </div>
      <ChatComposer ref="composer" v-model="current.draft" label="输入课程问题" :placeholder="composerPlaceholder"
        :busy="Boolean(activeThread)" :generating="isCurrentActive" :feedback="current.retry"
        :blocked="current.historyStatus === 'failed' ? '请先重试加载会话历史' : current.historyStatus ? '正在加载会话历史' : ''"
        :model-id="modelId" :models="models" :models-loading="modelsLoading"
        :model-blocked="modelBlocked" :retry-blocked="retryBlocked"
        @update:model-id="selectModel" @refresh-models="refreshModels"
        @send="sendCurrent" @retry="retryCurrent" @stop="stop">
        <label class="qa-web-search" :class="{ 'search-disabled': isLocalModel }"
          :title="isLocalModel ? '本地 Qwen 不使用联网搜索' : undefined">
          <input type="checkbox" :checked="!isLocalModel && webSearchEnabled" :disabled="isLocalModel || Boolean(activeThread)"
            :aria-describedby="isLocalModel ? 'qa-local-search-hint' : 'qa-web-search-hint'"
            @change="webSearchEnabled = ($event.target as HTMLInputElement).checked" />
          <span>联网搜索</span>
          <span v-if="isLocalModel" id="qa-local-search-hint" class="search-note">本地模式不联网</span>
        </label>
      </ChatComposer>
    </section>

    <el-drawer v-model="drawerOpen" title="问答会话" direction="ltr" size="min(88vw, 320px)" append-to-body>
      <ChatSessionList :sessions="sessions" :current-id="currentId" :active-id="activeId"
        @create="newSession" @select="selectSession" @remove="removeSession" />
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { type Component, computed, onActivated, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ChatDotRound } from '@element-plus/icons-vue'
import { v4 as uuidv4 } from 'uuid'
import ChatComposer from '@/components/chat/ChatComposer.vue'
import ChatSessionList from '@/components/chat/ChatSessionList.vue'
import ChatTranscript from '@/components/chat/ChatTranscript.vue'
import { useChatViewport } from '@/components/chat/useChatViewport'
import { parseChatTimestamp } from '@/components/chat/chatDates'
import { readChatDrafts, saveChatDrafts } from '@/components/chat/chatDraftStorage'
import '@/components/chat/chat-layout.css'
import client from '@/api/client'
import { useSSEChat, type ChatMessage, type ChatThread } from '@/composables/useSSEChat'
import { useChatModels } from '@/composables/useChatModels'
import { useAuthStore } from '@/stores/auth'
import { takeQaDraft, peekQaDraft, peekQaDraftContext, clearQaDraft } from '@/stores/qaDraft'
import { courseExamples, courseName } from '@/utils/courseNames'

defineProps<{
  courseField: Component
  courseHelp: string
  courseAction: string
  courseHint?: string
  draftHint: string
  composerPlaceholder: string
}>()

interface Session extends ChatThread {
  id: string
  name: string
  courseId: string
  activityAt?: number
  draftOrigin?: string
  historyStatus?: 'unloaded' | 'loading' | 'failed'
}
type HistoryMessage = Omit<ChatMessage, 'meta'> & { meta?: ChatMessage['meta'] | null }

function makeSession(): Session {
  return { id: 'student_session_' + uuidv4(), name: '新会话', courseId: '', messages: [], draft: '', activityAt: Date.now() }
}

const sessions = ref<Session[]>([makeSession()])
const currentId = ref(sessions.value[0].id)
const current = computed(() => sessions.value.find(session => session.id === currentId.value) ?? sessions.value[0])
const drawerOpen = ref(false)
const courseOpen = ref(false)
const composer = ref<InstanceType<typeof ChatComposer>>()
const { chatRoot, viewportStyle } = useChatViewport()
const webSearchEnabled = ref(false)
const { activeThread, live, progress, send, retry, stop } = useSSEChat()
const isCurrentActive = computed(() => activeThread.value === current.value)
const activeId = computed(() => sessions.value.find(session => session === activeThread.value)?.id)
const auth = useAuthStore()
const scopeTitle = ref('')
watch(() => [current.value?.courseId?.trim() ?? '', auth.user] as const, async ([id, user], _, onCleanup) => {
  if (!/^tc-[0-9a-f]{32}$/.test(id) || !user) { scopeTitle.value = courseName(id); return }
  scopeTitle.value = '班级课程'
  const request = new AbortController()
  onCleanup(() => request.abort())
  try {
    const { data } = await client.get<{ title: string }>(`/qa/courses/${id}/title`, { signal: request.signal })
    if (!request.signal.aborted) scopeTitle.value = data.title
  } catch {
    if (!request.signal.aborted) scopeTitle.value = '课程暂不可用'
  }
}, { immediate: true })
const route = useRoute()
const router = useRouter()
const examples = computed(() => courseExamples(current.value.courseId.trim()))
const draftConflict = ref(false)
const draftOrigin = computed(() => current.value.draftOrigin)
const storageKey = computed(() => auth.user
  ? 'edu-agent-qa-sessions:' + JSON.stringify([auth.user.tenantId, auth.user.userId])
  : '')
const {
  modelId, models, loading: modelsLoading, blocked: modelBlocked, blockReason,
  select: selectModel, forget: forgetModel, refresh: refreshModels,
} = useChatModels('qa', computed(() => current.value.id))
const isLocalModel = computed(() => modelId.value === 'local-qwen')
const retryBlocked = computed(() => current.value.retry ? blockReason(current.value.retry.payload.model_id) : '')

function restoreSessionIndex(key: string): {
  ids: string[]; courses: Record<string, string>; activity: Record<string, number>; current?: string
} {
  const empty = { ids: [], courses: {}, activity: {} }
  if (!key) return empty
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? '{}')
    const ids = Array.isArray(saved?.ids) ? saved.ids : []
    const sessionIds = [...new Set<string>(ids.filter((id: unknown): id is string =>
      typeof id === 'string' && /^student_session_[0-9a-f-]{36}$/i.test(id)))]
    return {
      ids: sessionIds,
      courses: Object.fromEntries(sessionIds.map(id => {
        const stored = saved?.courses?.[id]
        const courseId = typeof stored === 'string' ? stored.trim() : ''
        return [id, courseId.length <= 64 ? courseId : '']
      })),
      activity: Object.fromEntries(sessionIds.flatMap(id => {
        const time = saved?.activity?.[id]
        return typeof time === 'number' && Number.isFinite(time) && time > 0 && time <= Date.now() ? [[id, time] as const] : []
      })),
      current: typeof saved?.current === 'string' ? saved.current : undefined,
    }
  } catch { return empty }
}

watch(storageKey, (key) => {
  stop()
  const index = restoreSessionIndex(key)
  const drafts = readChatDrafts(key)
  sessions.value = index.ids.map((id, i) => ({
    id, name: '会话 ' + (i + 1), courseId: index.courses[id] ?? '',
    activityAt: index.activity[id],
    messages: [], draft: drafts.get(id) ?? '', historyStatus: 'unloaded',
  }))
  if (!sessions.value.length) sessions.value = [makeSession()]
  currentId.value = index.current && index.ids.includes(index.current) ? index.current : sessions.value[0].id
  courseOpen.value = false
  draftConflict.value = false
}, { flush: 'sync', immediate: true })

watch([storageKey, currentId, () => sessions.value.map(session =>
  [session.id, session.courseId.trim(), session.activityAt] as const)], ([key, id, courses]) => {
  if (!key) return
  try {
    localStorage.setItem(key, JSON.stringify({
      ids: courses.map(([sessionId]) => sessionId),
      courses: Object.fromEntries(courses.map(([sessionId, course]) => [sessionId, course])),
      activity: Object.fromEntries(courses.flatMap(([sessionId, , time]) => time ? [[sessionId, time]] : [])),
      current: id,
    }))
  } catch { /* Storage may be unavailable. Keep the in-memory session index. */ }
}, { immediate: true })

watch([storageKey, () => sessions.value.map(session => [session.id, session.draft] as const)], ([key, drafts]) => {
  saveChatDrafts(key, drafts)
})

function titleFor(message: string): string {
  const characters = Array.from(message)
  return characters.slice(0, 22).join('') + (characters.length > 22 ? '…' : '')
}

async function loadHistory(session: Session) {
  if (session.historyStatus !== 'unloaded' && session.historyStatus !== 'failed') return
  const key = storageKey.value
  session.historyStatus = 'loading'
  try {
    const { data } = await client.get<{ messages: HistoryMessage[] }>(
      `/qa/sessions/${encodeURIComponent(session.id)}/history`,
      { params: session.courseId ? { course_id: session.courseId } : {} },
    )
    if (storageKey.value !== key || !sessions.value.includes(session)) return
    session.messages = data.messages.map(({ role, content, meta, created_at }) => ({
      role, content, meta: meta ?? undefined, created_at,
    }))
    const latest = session.messages.reduce((time, message) => Math.max(time, parseChatTimestamp(message.created_at) ?? 0), 0)
    if (latest) session.activityAt = latest
    const firstQuestion = session.messages.find(message => message.role === 'user')
    session.name = firstQuestion ? titleFor(firstQuestion.content) : '新会话'
    session.historyStatus = undefined
  } catch {
    if (storageKey.value === key && sessions.value.includes(session)) session.historyStatus = 'failed'
  }
}
watch(current, session => { void loadHistory(session) }, { immediate: true })
function receiveQaDraft() {
  if (!auth.user || !peekQaDraft(String(auth.user.userId))) return
  if (current.value.draft.trim()) { draftConflict.value = true; return }
  applyQaDraft()
}
function applyQaDraft() {
  if (!auth.user) return
  const context = peekQaDraftContext(String(auth.user.userId))
  const draft = takeQaDraft(String(auth.user.userId))
  if (draft) {
    current.value.draft = draft
    current.value.draftOrigin = context?.source
  }
  draftConflict.value = false
}
function discardQaDraft() { clearQaDraft(); draftConflict.value = false }
// 按角色懒加载时，首次挂载可能晚于外层 KeepAlive 的激活。
onMounted(receiveQaDraft)
onActivated(receiveQaDraft)
onBeforeRouteLeave(discardQaDraft)

function selectSession(id: string) {
  courseOpen.value = false
  currentId.value = id
  drawerOpen.value = false
}

watch(() => [route.name, route.query.course_id, storageKey.value] as const, ([name, id, key]) => {
  if (name !== 'qa' || !key || typeof id !== 'string') return
  const courseId = id.trim()
  if (!courseId || courseId.length > 64) return
  const existing = sessions.value
    .filter(session => session.courseId.trim() === courseId)
    .reduce<Session | undefined>((latest, session) =>
      !latest || (session.activityAt ?? 0) > (latest.activityAt ?? 0) ? session : latest, undefined)
  if (existing) selectSession(existing.id)
  else {
    const session = makeSession()
    session.courseId = courseId
    sessions.value.unshift(session)
    selectSession(session.id)
  }
  // Consume the catalogue link so refresh restores whichever conversation was selected later.
  const query = { ...route.query }
  delete query.course_id
  void router.replace({ name: 'qa', query })
}, { immediate: true })

function newSession() {
  const session = makeSession()
  sessions.value.unshift(session)
  selectSession(session.id)
}

function removeSession(id: string) {
  if (activeId.value === id) return
  const index = sessions.value.findIndex(session => session.id === id)
  if (index < 0) return
  forgetModel(id)
  sessions.value.splice(index, 1)
  if (currentId.value !== id) return
  const neighbor = sessions.value[Math.min(index, sessions.value.length - 1)]
  if (neighbor) selectSession(neighbor.id)
  else newSession()
}

function useExample(example: string) {
  if (current.value.draft.trim() || current.value.historyStatus) return
  current.value.draft = example
  composer.value?.focus()
}

function sendCurrent() {
  const session = current.value
  const message = session.draft.trim()
  if (!message || activeThread.value || session.historyStatus || modelBlocked.value) return
  const courseId = session.courseId.trim()
  if (courseId.length > 64) return
  session.courseId = courseId
  if (!session.messages.length) {
    session.name = titleFor(message)
  }
  session.draftOrigin = undefined
  session.activityAt = Date.now()
  void send(session, '/qa/chat/stream', {
    session_id: session.id, message, model_id: modelId.value,
    enable_web_search: !isLocalModel.value && webSearchEnabled.value,
    ...(courseId ? { course_id: courseId } : {}),
  })
}

function retryCurrent() {
  if (!current.value.historyStatus && !retryBlocked.value) {
    void retry(current.value, !isLocalModel.value && webSearchEnabled.value)
  }
}
</script>

<style scoped>
.qa-page { grid-template-columns: minmax(160px, 215px) minmax(0, 1fr); }
.qa-header-actions { display: flex; flex: none; align-items: center; gap: 6px; }
.qa-session-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mobile-sessions { display: none; min-height: 44px; }
.draft-origin { background: var(--edu-soft); }
.draft-notice { background: #fff7e5; }
.qa-web-search { display: inline-flex; align-items: center; min-height: 44px; gap: 6px; cursor: pointer; font-size: 13px; }
.qa-web-search input { width: 18px; height: 18px; margin: 0; accent-color: var(--edu-accent); }
.search-disabled { color: var(--edu-muted); cursor: default; }
.search-note { font-size: 12px; }
@media (max-width: 1100px) {
  .qa-page { grid-template-columns: minmax(0, 1fr); }
  .agent-chat-sessions { display: none; }
  .mobile-sessions { display: inline-flex; }
}
</style>
