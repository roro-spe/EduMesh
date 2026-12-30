
import { onDeactivated, onUnmounted, ref, shallowRef } from 'vue'
import { useRouter } from 'vue-router'
import { v4 as uuidv4 } from 'uuid'
import { useAuthStore } from '@/stores/auth'
import { MODEL_NAMES, type ChatModelId } from './useChatModels'
import type { AssistantWorkflow } from '@/api/assistant'

export interface RoutingDecision {
  agent_type: string
  agent_display: string
  confidence: number
  reason: string
  execution_mode: string
}

export interface GuidanceInfo {
  message: string
  action_label: string
  action_url: string
}

interface PipelineStep {
  step: number
  agent_type: string
  label: string
  desc: string
  action_label: string
  action_url: string
  tip: string
}

export interface PipelinePlan {
  title: string
  intro: string
  steps: PipelineStep[]
}

export interface AgentTraceStep {
  agent: string
  node: string
  title: string
  tools: string[]
  summary: string
  duration_ms: number
  status: string
}

export interface AnswerMeta {
  paper_turn_id?: string
  answer_mode?: string
  sources?: string[]
  citations?: Array<{ course_id: string; chapter_id: string; title: string; quote?: string }>
  requested_model_id?: ChatModelId
  actual_model_id?: ChatModelId | null
  model_fallback_used?: boolean
  model_fallback_reason?: string | null
  assistant_workflow?: AssistantWorkflow
  agent_trace?: AgentTraceStep[]
}

type StreamEvent =
  | { type: 'progress'; stage: string }
  | { type: 'token'; content: string }
  | ({ type: 'meta' } & AnswerMeta)
  | ({ type: 'routing_decision' } & RoutingDecision)
  | ({ type: 'guidance' } & GuidanceInfo)
  | ({ type: 'pipeline_plan' } & PipelinePlan)
  | ({ type: 'assistant_workflow' } & AssistantWorkflow)
  | { type: 'agent_trace'; step?: Partial<AgentTraceStep> }
  | { type: 'error'; code?: string; message?: string }
  | { type: 'done' }

type ChatEndpoint = '/qa/chat/stream' | '/chat/stream'
type ChatPayload = {
  session_id: string
  message: string
  course_id?: string
  enable_web_search?: boolean
  model_id: ChatModelId
}
type ChatRequest = ChatPayload & { request_id: string }

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  created_at?: string
  partial?: boolean
  meta?: AnswerMeta
  routing?: RoutingDecision
  guidance?: GuidanceInfo
  plan?: PipelinePlan
}

export interface ChatThread {
  messages: ChatMessage[]
  draft: string
  scrollTop?: number
  retry?: { endpoint: ChatEndpoint; payload: ChatRequest; notice: string; stopped: boolean }
}

class ChatStreamError extends Error {}

async function consumeEvents(response: Response, signal: AbortSignal, receive: (event: StreamEvent) => void) {
  if (!response.body) throw new Error('Missing response stream')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let data: string[] = []
  let completed = false

  function readLine(raw: string) {
    const line = raw.endsWith('\r') ? raw.slice(0, -1) : raw
    if (line.startsWith('data:')) {
      const value = line.slice(5)
      data.push(value.startsWith(' ') ? value.slice(1) : value)
      return
    }
    if (line || !data.length) return
    const payload = data.join('\n')
    data = []
    let event: StreamEvent
    try {
      event = JSON.parse(payload) as StreamEvent
    } catch {
      return
    }
    if (!event || typeof event !== 'object') return
    signal.throwIfAborted()
    if (event.type === 'error') throw new ChatStreamError(event.message || '回答生成失败，请重试。')
    if (event.type === 'done') completed = true
    else receive(event)
  }

  try {
    while (!completed) {
      const { value, done } = await reader.read()
      signal.throwIfAborted()
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true })
      let end = buffer.indexOf('\n')
      while (end !== -1 && !completed) {
        readLine(buffer.slice(0, end))
        buffer = buffer.slice(end + 1)
        end = buffer.indexOf('\n')
      }
      if (done) {
        if (buffer && !completed) readLine(buffer)
        if (!completed) readLine('')
        break
      }
    }
    if (!completed) throw new ChatStreamError('连接中断，回答可能不完整。')
  } finally {
    void reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

export function useSSEChat() {
  const auth = useAuthStore()
  const router = useRouter()
  const activeThread = shallowRef<ChatThread>()
  const live = ref<ChatMessage>({ role: 'assistant', content: '' })
  const progress = ref('')
  let controller: AbortController | undefined

  function stop() {
    controller?.abort()
  }
  onDeactivated(stop)
  onUnmounted(stop)

  async function run(thread: ChatThread, endpoint: ChatEndpoint, payload: ChatRequest, retrying = false) {
    if (controller) return
    const request = new AbortController()
    controller = request
    activeThread.value = thread
    live.value = { role: 'assistant', content: '' }
    progress.value = '正在准备回答…'
    const previousPartial = retrying && thread.messages[thread.messages.length - 1]?.partial
      ? thread.messages[thread.messages.length - 1] : undefined
    thread.retry = undefined

    try {
      const response = await fetch((import.meta.env.VITE_API_BASE_URL ?? '') + '/api/v1' + endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Accept': 'text/event-stream',
          'Authorization': 'Bearer ' + auth.token,
        },
        body: JSON.stringify(payload),
        signal: request.signal,
      })

      if (response.status === 401) {
        await response.body?.cancel()
        auth.logout()
        void router.replace('/login')
        return
      }
      if (!response.ok) {
        await response.body?.cancel()
        throw new ChatStreamError(response.status === 429
          ? '请求过于频繁，请稍后重试。'
          : response.status === 403 ? '当前账户没有权限发送这条消息。'
          : response.status === 503 ? `${MODEL_NAMES[payload.model_id]}暂不可用，请重试或改选模型。`
          : response.status === 422 ? '请求参数无效，请检查课程范围和回答模型。'
          : '暂时无法获取回答，请重试。')
      }

      await consumeEvents(response, request.signal, (event) => {
        if (event.type === 'progress') {
          const stage = event.stage
          if (/^正在(读取业务数据|生成(教案|试卷)草稿)$/.test(stage)) progress.value = stage + '…'
          else if (/互联网|联网/.test(stage)) progress.value = '正在搜索公开网页…'
          else if (/检索|召回|精排/.test(stage)) progress.value = '正在查找相关资料…'
          else if (/理解|改写/.test(stage)) progress.value = '正在理解问题…'
          else progress.value = '正在准备回答…'
        }
        else if (event.type === 'token' && typeof event.content === 'string') {
          live.value.content += event.content
          progress.value = ''
        } else if (event.type === 'meta') live.value.meta = { ...live.value.meta, ...event }
        else if (event.type === 'agent_trace' && event.step) {
          const step: AgentTraceStep = {
            agent: String(event.step.agent || 'supervisor'),
            node: String(event.step.node || 'unknown'),
            title: String(event.step.title || event.step.node || '执行步骤'),
            tools: Array.isArray(event.step.tools) ? event.step.tools.map(String) : [],
            summary: String(event.step.summary || ''),
            duration_ms: Number.isFinite(Number(event.step.duration_ms)) ? Number(event.step.duration_ms) : 0,
            status: String(event.step.status || 'completed'),
          }
          live.value.meta = { ...live.value.meta, agent_trace: [...(live.value.meta?.agent_trace || []), step] }
        }
        else if (event.type === 'routing_decision') live.value.routing = event
        else if (event.type === 'guidance') live.value.guidance = event
        else if (event.type === 'pipeline_plan') live.value.plan = event
        else if (event.type === 'assistant_workflow') live.value.meta = { ...live.value.meta, assistant_workflow: event }
      })

      if (!live.value.content.trim() && !live.value.guidance && !live.value.plan) {
        throw new ChatStreamError('服务没有返回回答，请重试。')
      }
      if (previousPartial) {
        const index = thread.messages.indexOf(previousPartial)
        if (index !== -1) thread.messages.splice(index, 1)
      }
      thread.messages.push({ ...live.value, created_at: new Date().toISOString() })
    } catch (error) {
      const stopped = request.signal.aborted
      if (live.value.content.trim()) {
        const partial: ChatMessage = {
          role: 'assistant', content: live.value.content, partial: true, created_at: new Date().toISOString(),
          meta: live.value.meta,
        }
        const index = previousPartial ? thread.messages.indexOf(previousPartial) : -1
        if (index === -1) thread.messages.push(partial)
        else thread.messages.splice(index, 1, partial)
      }
      thread.retry = {
        endpoint,
        payload,
        notice: stopped ? '已停止接收回答。' : error instanceof ChatStreamError ? error.message : '连接失败，请检查网络后重试。',
        stopped,
      }
    } finally {
      controller = undefined
      activeThread.value = undefined
      live.value = { role: 'assistant', content: '' }
      progress.value = ''
    }
  }

  function send(thread: ChatThread, endpoint: ChatEndpoint, payload: ChatPayload) {
    if (controller) return
    thread.draft = ''
    thread.messages.push({ role: 'user', content: payload.message, created_at: new Date().toISOString() })
    return run(thread, endpoint, { ...payload, request_id: uuidv4() })
  }

  function retry(thread: ChatThread, allowWebSearch: boolean) {
    const interrupted = thread.retry
    if (!interrupted) return
    const payload = interrupted.payload.enable_web_search && !allowWebSearch
      ? { ...interrupted.payload, enable_web_search: false, request_id: uuidv4() }
      : interrupted.payload
    return run(thread, interrupted.endpoint, payload, true)
  }

  return { activeThread, live, progress, send, retry, stop }
}
