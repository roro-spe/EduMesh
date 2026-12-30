
<template>
  <div ref="chatRoot" class="agent-chat unified-page" :class="{ 'keyboard-open': viewportStyle }" :style="viewportStyle">
    <section class="agent-chat-panel" aria-labelledby="assistant-heading">
      <header class="agent-chat-header">
        <div>
          <h1 id="assistant-heading">AI 助手</h1>
          <p>{{ assistantIntro }}</p>
        </div>
        <details class="chat-help">
          <summary>帮助</summary>
          <div class="chat-help-content">
            <p>在 <RouterLink to="/qa">课程问答</RouterLink> 中可按课程资料检索并查看参考来源。</p>
            <slot name="help" />
          </div>
        </details>
      </header>

      <div class="chat-scope">
        <button type="button" class="chat-scope-toggle" :aria-expanded="editingCourse"
          aria-controls="assistant-course-panel" @click="toggleCourse">
          <span>回答范围</span><strong>{{ (courseLabel ? courseLabel(courseId) : courseId) || '通用问答' }}</strong>
          <span class="chat-scope-action">{{ editingCourse ? '收起' : '修改' }}</span>
        </button>
        <form v-show="editingCourse" id="assistant-course-panel" class="chat-course" @submit.prevent="applyCourse">
          <component :is="courseField" v-if="editingCourse" id="assistant-course" v-model="courseInput" :disabled="Boolean(activeThread)" />
          <div class="chat-course-actions">
            <el-button @click="cancelCourse">取消</el-button>
            <el-button native-type="submit" type="primary" :disabled="!courseChanged || Boolean(activeThread)">应用课程</el-button>
          </div>
          <p class="chat-course-hint">按课程保存草稿。切换后将恢复该课程已有的草稿。</p>
        </form>
      </div>

      <ChatTranscript :key="courseId" :scope-label="(courseLabel ? courseLabel(courseId) : courseId) || '通用问答'" :messages="thread.messages" :live="isGenerating ? live : undefined"
        :progress="isGenerating ? progress : ''" assistant-name="AI 助手" :saved-scroll="thread.scrollTop"
        @scroll-position="thread.scrollTop = $event">
        <template #workflow="{ workflow }"><slot name="workflow" :workflow="workflow" /></template>
        <template #actions="{ message }"><slot name="actions" :message="message" /></template>
        <template #empty>
          <section class="agent-chat-empty" aria-label="示例提示">
            <p v-if="loading" role="status">正在加载聊天记录…</p>
            <div v-else-if="historyError">
              <p role="alert">聊天记录加载失败。</p>
              <el-button @click="loadHistory">重试</el-button>
            </div>
            <template v-else>
              <p>{{ emptyIntro }}</p>
              <div class="agent-chat-examples">
                <button v-for="example in examples" :key="example" type="button"
                  :disabled="Boolean(thread.draft.trim()) || editingCourse" @click="useExample(example)">
                  {{ example }}
                </button>
              </div>
            </template>
          </section>
        </template>
      </ChatTranscript>

      <div v-if="pendingConflict" class="pending-notice" role="status">
        首页的问题尚未发送。确认当前课程范围后可手动发送，已有草稿会保留。
        <el-button :disabled="Boolean(activeThread) || editingCourse || loading || historyError || Boolean(modelBlocked)"
          @click="sendPending(true)">发送首页问题</el-button>
        <el-button @click="discardPending">取消首页问题</el-button>
      </div>

      <details v-if="thread.messages.length || live?.content" class="assistant-shortcuts">
        <summary>{{ shortcutsLabel }}</summary>
        <div class="agent-chat-examples">
          <button v-for="example in examples" :key="example" type="button"
            :disabled="Boolean(thread.draft.trim()) || editingCourse || Boolean(activeThread)"
            @click="useExample(example)">{{ example }}</button>
        </div>
      </details>

      <ChatComposer ref="composer" v-model="thread.draft" :label="composerLabel" :placeholder="composerPlaceholder"
        :busy="Boolean(activeThread)" :generating="isGenerating" :feedback="thread.retry"
        :blocked="editingCourse ? '请先应用或取消课程修改' : loading ? '正在加载聊天记录' : historyError ? '请先重试加载聊天记录' : ''"
        :model-id="modelId" :models="models" :models-loading="modelsLoading"
        :model-blocked="modelBlocked" :retry-blocked="retryBlocked"
        @update:model-id="selectModel" @refresh-models="refreshModels"
        @send="sendCurrent" @retry="retryCurrent" @stop="stop">
        <label class="assistant-web-search">
          <input type="checkbox" :checked="!isLocalModel && webSearchEnabled" :disabled="isLocalModel || Boolean(activeThread)"
            @change="webSearchEnabled = ($event.target as HTMLInputElement).checked" />
          <span>联网搜索{{ isLocalModel ? '（本地模式不可用）' : '' }}</span>
        </label>
      </ChatComposer>
    </section>
  </div>
</template>

<script setup lang="ts">
import { type Component, computed, onActivated, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import client from '@/api/client'
import ChatComposer from '@/components/chat/ChatComposer.vue'
import ChatTranscript from '@/components/chat/ChatTranscript.vue'
import { useChatViewport } from '@/components/chat/useChatViewport'
import { readChatDrafts, saveChatDrafts } from '@/components/chat/chatDraftStorage'
import '@/components/chat/chat-layout.css'
import { useSSEChat, type ChatMessage, type ChatThread } from '@/composables/useSSEChat'
import { useChatModels } from '@/composables/useChatModels'
import { useAuthStore } from '@/stores/auth'
import { takePendingMessage, peekPendingMessage, clearPendingMessage } from '@/stores/pendingMessage'

defineProps<{
  assistantIntro: string
  emptyIntro: string
  composerLabel: string
  composerPlaceholder: string
  shortcutsLabel: string
  examples: string[]
  courseField: Component
  courseLabel?: (id: string) => string
}>()

const auth = useAuthStore()
const { chatRoot, viewportStyle } = useChatViewport()
const composer = ref<InstanceType<typeof ChatComposer>>()
const thread = ref<ChatThread>({ messages: [], draft: '' })
const { activeThread, live, progress, send, retry, stop } = useSSEChat()
const isGenerating = computed(() => activeThread.value === thread.value)
const courseStorageKey = computed(() => auth.user
  ? 'edu-agent-assistant-course:' + JSON.stringify([auth.user.tenantId, auth.user.userId])
  : '')
const courseId = ref('')
const courseInput = ref('')
const editingCourse = ref(false)
const courseChanged = computed(() => courseInput.value.trim() !== courseId.value)
let courseDrafts = new Map<string, string>()
const courseScroll = new Map<string, number | undefined>()
const courseParams = computed(() => courseId.value ? { course_id: courseId.value } : {})
const sessionId = computed(() => auth.user ? 'unified_' + auth.user.userId : '')
const {
  modelId, models, loading: modelsLoading, blocked: modelBlocked, blockReason,
  select: selectModel, refresh: refreshModels,
} = useChatModels('assistant', sessionId, courseId)
const webSearchEnabled = ref(false)
const isLocalModel = computed(() => modelId.value === 'local-qwen')
const retryBlocked = computed(() => thread.value.retry ? blockReason(thread.value.retry.payload.model_id) : '')
const loading = ref(false)
const historyError = ref(false)
const pendingConflict = ref(false)
let historyRequest: AbortController | undefined

async function loadHistory() {
  historyRequest?.abort()
  loading.value = false
  historyError.value = false
  if (!sessionId.value) return
  const request = new AbortController()
  historyRequest = request
  loading.value = true
  historyError.value = false
  try {
    const { data } = await client.get<{ messages: ChatMessage[] }>('/chat/history', {
      params: { session_id: sessionId.value, ...courseParams.value },
      signal: request.signal,
    })
    if (!request.signal.aborted) {
      thread.value.messages = data.messages
      loading.value = false
    }
  } catch {
    if (!request.signal.aborted) historyError.value = true
  } finally {
    if (historyRequest === request) loading.value = false
  }
}

watch(courseStorageKey, key => {
  stop()
  courseDrafts = readChatDrafts(key)
  courseScroll.clear()
  let saved = ''
  try { if (key) saved = (localStorage.getItem(key) ?? '').trim() } catch { /* Storage can be unavailable. */ }
  courseInput.value = courseId.value = saved.length <= 64 ? saved : ''
  editingCourse.value = false
  thread.value = { messages: [], draft: courseDrafts.get(courseId.value) ?? '' }
  pendingConflict.value = false
  void loadHistory()
}, { immediate: true })
watch([courseStorageKey, courseId, () => thread.value.draft], ([key, course, draft]) => {
  if (!key) return
  courseDrafts.set(course, draft)
  saveChatDrafts(key, courseDrafts, { keepEmpty: true })
})
onUnmounted(() => historyRequest?.abort())
onActivated(() => sendPending())
watch([loading, modelsLoading], () => sendPending())
onBeforeRouteLeave(() => { clearPendingMessage(); pendingConflict.value = false })

function cancelCourse() {
  courseInput.value = courseId.value
  editingCourse.value = false
}

function toggleCourse() {
  if (editingCourse.value) cancelCourse()
  else editingCourse.value = true
}

function applyCourse() {
  const id = courseInput.value.trim()
  if (!editingCourse.value || activeThread.value || id.length > 64 || !courseChanged.value) return
  const targetDraft = courseDrafts.get(id)
  const outgoingDraft = thread.value.draft
  courseDrafts.set(courseId.value, outgoingDraft)
  courseScroll.set(courseId.value, thread.value.scrollTop)
  courseInput.value = courseId.value = id
  editingCourse.value = false
  try {
    if (courseStorageKey.value) localStorage.setItem(courseStorageKey.value, id)
  } catch { /* The scope still applies for this visit. */ }
  thread.value = { messages: [], draft: targetDraft ?? outgoingDraft, scrollTop: courseScroll.get(id) }
  void loadHistory()
}

function sendScoped(message: string) {
  const id = modelId.value
  void send(thread.value, '/chat/stream', {
    session_id: sessionId.value, message, model_id: id, ...courseParams.value,
    enable_web_search: !isLocalModel.value && webSearchEnabled.value,
  })
}

function sendPending(force = false) {
  if (!auth.user || !sessionId.value || loading.value || historyError.value || modelsLoading.value) return
  if (!peekPendingMessage(String(auth.user.userId))) return
  if (modelBlocked.value || activeThread.value || editingCourse.value
    || (!force && (pendingConflict.value || courseId.value || thread.value.draft.trim()))) {
    pendingConflict.value = true
    return
  }
  const draft = thread.value.draft
  const message = takePendingMessage(String(auth.user.userId))
  pendingConflict.value = false
  if (message) {
    sendScoped(message)
    thread.value.draft = draft
  }
}
function discardPending() { clearPendingMessage(); pendingConflict.value = false }

function useExample(example: string) {
  if (thread.value.draft.trim() || editingCourse.value) return
  thread.value.draft = example
  composer.value?.focus()
}

function sendCurrent() {
  const message = thread.value.draft.trim()
  if (message && sessionId.value && !activeThread.value && !loading.value && !historyError.value
    && !editingCourse.value && !modelBlocked.value) {
    sendScoped(message)
  }
}

function retryCurrent() {
  if (!loading.value && !historyError.value && !editingCourse.value && !retryBlocked.value) {
    void retry(thread.value, !isLocalModel.value && webSearchEnabled.value)
  }
}
</script>

<style scoped>
.assistant-shortcuts { width: min(100% - 24px, 920px); margin: 2px auto; color: var(--edu-muted); font-size: 13px; }
.assistant-shortcuts summary { width: fit-content; cursor: pointer; padding: 6px 0; }
.assistant-shortcuts .agent-chat-examples { margin: 2px 0; max-height: 110px; overflow-y: auto; }
.pending-notice { color: #5b4a19; background: #fff7e5; }
.assistant-web-search { display: inline-flex; align-items: center; gap: 6px; min-height: 44px; font-size: 13px; color: var(--edu-ink); }
</style>
