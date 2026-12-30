
<template>
  <div class="transcript-frame">
  <section ref="scroller" class="transcript" aria-label="对话消息" tabindex="0" @scroll.passive="trackScroll">
    <slot v-if="!messages.length && !live" name="empty" />
    <div ref="messageList">
    <div v-for="({ message, date, streaming, longAnswer }, index) in visibleMessages" :key="index" class="message-row">
      <p v-if="date" class="message-date">{{ date }}</p>
      <ChatBubble :role="message.role" :sources="message.meta?.sources" :citations="message.meta?.citations" :assistant-name="assistantName">
        <RoutingDecisionCard
          v-if="message.routing"
          :agent-type="message.routing.agent_type" :agent-display="message.routing.agent_display"
          :confidence="message.routing.confidence" :reason="message.routing.reason"
          :execution-mode="message.routing.execution_mode"
        />
        <AgentTraceCard v-if="message.meta?.agent_trace?.length" :steps="message.meta.agent_trace" />
        <template v-if="message.guidance">
          <p class="guidance-copy">{{ message.guidance.message }}</p>
          <RouterLink v-if="message.guidance.action_label && message.guidance.action_url"
            :to="message.guidance.action_url" class="guidance-action">
            {{ message.guidance.action_label }} <el-icon aria-hidden="true"><ArrowRight /></el-icon>
          </RouterLink>
        </template>
        <p v-else-if="message.role === 'user'" class="user-message">{{ message.content }}</p>
        <template v-else-if="message.content">
          <p v-if="scopeLabel" class="answer-context">会话范围 · {{ scopeLabel }}</p>
          <div :id="answerId + '-' + index">
            <p v-if="longAnswer && !expanded.has(index)" class="answer-preview">{{ preview(message.content) }}…</p>
            <MarkdownRenderer v-else :content="message.content" show-code-tools :copyable="!streaming" />
          </div>
          <button v-if="longAnswer" class="copy-answer" type="button" :aria-controls="answerId + '-' + index"
            :aria-expanded="expanded.has(index)" @click="toggleAnswer(index)">
            {{ expanded.has(index) ? '收起回答' : '展开完整回答' }}
          </button>
        </template>
        <PipelinePlanCard v-if="message.plan"
          :title="message.plan.title" :intro="message.plan.intro" :steps="message.plan.steps"
        />
        <slot v-if="message.meta?.assistant_workflow" name="workflow" :workflow="message.meta.assistant_workflow" />
        <p v-if="streaming" class="progress" role="status"><span class="streaming-dot" aria-hidden="true" />{{ progress || '正在生成…' }}</p>
        <p v-if="message.partial" class="answer-label">未完整生成</p>
        <p v-else-if="message.meta?.answer_mode" class="answer-label">{{ modeLabel(message.meta.answer_mode) }}</p>
        <p v-if="isChatModelId(message.meta?.actual_model_id)" class="model-label">
          <template v-if="message.meta?.model_fallback_used && message.meta.actual_model_id === 'local-qwen'">
            {{ message.meta.model_fallback_reason || '已转用本地 Qwen' }}
          </template>
          <template v-else>{{ MODEL_NAMES[message.meta.actual_model_id] }}</template>
        </p>
        <template v-if="message.role === 'assistant' && !streaming && (message.content || message.guidance || message.plan)" #actions>
          <slot name="actions" :message="message" />
          <button type="button" class="copy-answer" @click="copyAnswer(index, message)">复制回答</button>
          <span v-if="copyFeedback?.index === index" role="status" class="copy-feedback">{{ copyFeedback.text }}</span>
        </template>
      </ChatBubble>
    </div>
    </div>
  </section>
  <Transition name="jump-fade">
    <button v-if="!pinned" type="button" class="jump-latest" @click="jumpLatest">回到最新消息 ↓</button>
  </Transition>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import { ArrowRight } from '@element-plus/icons-vue'
import type { ChatMessage } from '@/composables/useSSEChat'
import { isChatModelId, MODEL_NAMES } from '@/composables/useChatModels'
import ChatBubble from './ChatBubble.vue'
import MarkdownRenderer from './MarkdownRenderer.vue'
import PipelinePlanCard from './PipelinePlanCard.vue'
import RoutingDecisionCard from './RoutingDecisionCard.vue'
import AgentTraceCard from './AgentTraceCard.vue'
import { chatDateLabel, parseChatTimestamp } from './chatDates'
import { copyChatText } from './copyChatText'

const props = defineProps<{
  messages: ChatMessage[]; live?: ChatMessage; progress?: string; assistantName?: string; savedScroll?: number; scopeLabel?: string
}>()
const emit = defineEmits<{ scrollPosition: [number | undefined] }>()
const scroller = ref<HTMLElement>()
const messageList = ref<HTMLElement>()
const pinned = ref(props.savedScroll === undefined)
let initialScroll = props.savedScroll
let resizeObserver: ResizeObserver | undefined
let scrollRaf: number | undefined
const copyFeedback = ref<{ index: number; text: string }>()
const answerId = useId()
const expanded = ref(new Set<number>())
let feedbackTimer: number | undefined

function preview(text: string) {
  return Array.from(text.slice(0, 440)).slice(0, 220).join('').split('\n').slice(0, 6).join('\n').trimEnd()
}
function toggleAnswer(index: number) {
  const answer = document.getElementById(answerId + '-' + index)
  if (expanded.value.has(index)) expanded.value.delete(index)
  else expanded.value.add(index)
  // Keep the start of the answer in view while the reader changes its length.
  pinned.value = false
  void nextTick(() => {
    answer?.scrollIntoView({ block: 'nearest', behavior: 'instant' })
    trackScroll()
  })
}
const visibleMessages = computed(() => {
  const messages = props.live ? [...props.messages, props.live] : props.messages
  let previousDate: string | undefined
  return messages.map((message, index) => {
    const time = parseChatTimestamp(message.created_at)
    const currentDate = time ? chatDateLabel(time) : undefined
    const date = currentDate && previousDate !== currentDate ? currentDate : undefined
    if (currentDate) previousDate = currentDate
    const streaming = Boolean(props.live) && index === props.messages.length
    const longAnswer = !streaming && message.role === 'assistant' && !!message.content
      && (message.content.length > 700 || message.content.split('\n', 16).length === 16)
    return { message, date, streaming, longAnswer }
  })
})

function modeLabel(mode: string) {
  if (mode === 'assistant_data') return '基于系统记录'
  if (mode === 'assistant_draft') return '任务草稿'
  if (mode === 'clarify_course') return '请选择课程'
  if (mode === 'rag') return '参考课程知识库'
  if (mode === 'web_augmented') return '参考联网搜索'
  return '通用回答'
}

let lastAutoScrollTop: number | undefined
function scrollToBottom() {
  const el = scroller.value
  if (!el || !pinned.value || initialScroll !== undefined) return
  el.scrollTop = el.scrollHeight
  lastAutoScrollTop = el.scrollTop
}

function trackScroll() {
  const el = scroller.value
  if (!el || initialScroll !== undefined) return
  // A queued scroll from before a card grew still points to the previous bottom.
  if (pinned.value && el.scrollTop === lastAutoScrollTop) {
    if (el.scrollHeight - el.scrollTop - el.clientHeight > 1) followLatest()
    return
  }
  lastAutoScrollTop = undefined
  pinned.value = el.scrollHeight - el.scrollTop - el.clientHeight < 56
  emit('scrollPosition', pinned.value ? undefined : el.scrollTop)
}

function followLatest() {
  if (!pinned.value || scrollRaf !== undefined) return
  scrollRaf = requestAnimationFrame(() => {
    scrollRaf = undefined
    scrollToBottom()
  })
}

function jumpLatest() {
  initialScroll = undefined
  pinned.value = true
  emit('scrollPosition', undefined)
  scroller.value?.focus({ preventScroll: true })
  void followLatest()
}

async function copyAnswer(index: number, message: ChatMessage) {
  try {
    const plan = message.plan
    const text = message.guidance?.message || message.content || (plan
      ? [plan.title, plan.intro, ...plan.steps.map(step => `${step.label}：${step.desc}`)].join('\n')
      : '')
    await copyChatText(text)
    copyFeedback.value = { index, text: '已复制' }
  } catch {
    copyFeedback.value = { index, text: '复制失败，可选中文本手动复制' }
  } finally {
    window.clearTimeout(feedbackTimer)
    feedbackTimer = window.setTimeout(() => { copyFeedback.value = undefined }, 3000)
  }
}

async function initializeScroll() {
  if (initialScroll === undefined) {
    void followLatest()
    return
  }
  if (!props.messages.length) return
  await nextTick()
  const el = scroller.value
  if (el && initialScroll !== undefined) {
    el.scrollTop = initialScroll
    initialScroll = undefined
    trackScroll()
  }
}

onMounted(() => {
  void initializeScroll()
  if (scroller.value && typeof ResizeObserver !== 'undefined') {
    // Workflow cards can finish loading after history has already scrolled.
    resizeObserver = new ResizeObserver(scrollToBottom)
    resizeObserver.observe(scroller.value)
    if (messageList.value) resizeObserver.observe(messageList.value)
  }
})
onUnmounted(() => {
  window.clearTimeout(feedbackTimer)
  resizeObserver?.disconnect()
  if (scrollRaf !== undefined) cancelAnimationFrame(scrollRaf)
})
watch([
  () => props.messages.length, () => props.live?.content,
  () => props.live?.routing, () => props.live?.guidance, () => props.live?.plan, () => props.live?.meta, () => props.progress,
], initializeScroll)
</script>

<style scoped>
.transcript-frame { position: relative; display: flex; flex: 1; min-height: 0; min-width: 0; }
.transcript { flex: 1; min-height: 0; min-width: 0; overflow-y: auto; overscroll-behavior: contain; padding: clamp(10px, 2.5vw, 24px); background: #f5f8ff; scrollbar-gutter: stable; }
.message-row { max-width: 920px; margin-inline: auto; }
.message-date { margin: 0 0 12px; text-align: center; font-size: 12px; color: var(--edu-muted); }
.transcript:focus-visible { outline-offset: -3px; }
.answer-context { margin: 0 0 8px; color: var(--edu-muted); font-size: 13px; overflow-wrap: anywhere; }
.answer-preview { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.75; }
.user-message { margin: 0; white-space: pre-wrap; }
.progress, .answer-label, .model-label { margin: 0; font-size: 13px; color: var(--edu-muted); }
.answer-label { margin-top: 8px; padding-top: 6px; border-top: 1px solid var(--edu-border); }
.model-label { margin-top: 6px; overflow-wrap: anywhere; }
.progress { margin-top: 6px; display: inline-flex; align-items: center; gap: 7px; }
.streaming-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--edu-accent); animation: stream-pulse 1.1s ease-in-out infinite; }
@keyframes stream-pulse {
  0%, 100% { opacity: .35; transform: scale(.85); }
  50% { opacity: 1; transform: scale(1.1); }
}
.copy-answer, :slotted(.copy-answer), .jump-latest { min-height: 44px; color: var(--edu-accent); background: var(--edu-surface); border-radius: 10px; cursor: pointer; }
.copy-answer, :slotted(.copy-answer) { padding: 0 8px; margin-inline-start: -8px; border: 0; background: transparent; }
.copy-answer:hover, :slotted(.copy-answer:hover) { background: var(--edu-soft); }
.copy-feedback { margin-inline-start: 6px; color: var(--edu-muted); font-size: 12px; }
.jump-latest { position: absolute; inset-inline-end: 16px; bottom: 8px; border: 1px solid var(--edu-border); padding: 0 14px; box-shadow: 0 4px 16px #12254b19; transition: background-color 150ms ease, transform 150ms ease; }
.jump-latest:hover { background: var(--edu-soft); }
@media (max-width: 600px) {
  .transcript-frame { flex-direction: column; }
  .jump-latest { position: static; align-self: stretch; flex-shrink: 0; min-height: 38px; border-radius: 0; box-shadow: none; }
}
.jump-fade-enter-active, .jump-fade-leave-active { transition: opacity 160ms ease, transform 160ms ease; }
.jump-fade-enter-from, .jump-fade-leave-to { opacity: 0; transform: translateY(6px); }
.guidance-copy { margin: 0 0 9px; }
.guidance-action { display: inline-flex; align-items: center; gap: 5px; min-height: 38px; padding: 0 14px; border: 1px solid var(--edu-border); border-radius: 999px; background: var(--edu-soft); color: var(--edu-accent); font-size: 13.5px; font-weight: 650; text-decoration: none; transition: border-color 150ms ease, filter 150ms ease; }
.guidance-action:hover { border-color: var(--edu-accent); filter: brightness(.97); text-decoration: none; }
</style>
