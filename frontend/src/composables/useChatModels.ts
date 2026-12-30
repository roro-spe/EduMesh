import { computed, onUnmounted, reactive, ref, watch, type Ref } from 'vue'
import client from '@/api/client'
import { useAuthStore } from '@/stores/auth'

export const MODEL_NAMES = {
  auto: '自动选择',
  'deepseek-chat': 'DeepSeek Chat',
  'local-qwen': '本地 Qwen',
}

export type ChatModelId = keyof typeof MODEL_NAMES
type ChatScene = 'qa' | 'assistant'
export interface ChatModel {
  id: ChatModelId
  name: string
  available: boolean
  capabilities: string[]
  reason?: string | null
}
interface ChatModelDirectory {
  default_model_id: ChatModelId
  models: ChatModel[]
}

export function isChatModelId(value: unknown): value is ChatModelId {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(MODEL_NAMES, value)
}

export function useChatModels(scene: ChatScene, sessionId: Ref<string>, courseId?: Ref<string>) {
  const auth = useAuthStore()
  const identity = computed(() => auth.user ? [auth.user.tenantId, auth.user.userId] : null)
  const storageKey = computed(() => keyFor(sessionId.value))
  const selections = reactive(new Map<string, ChatModelId>())
  const modelId = computed(() => {
    const key = storageKey.value
    if (selections.has(key)) return selections.get(key)!
    try {
      const stored = key ? localStorage.getItem(key) : null
      if (isChatModelId(stored)) return stored
    } catch { /* Storage may be unavailable. */ }
    return 'auto'
  })
  const models = ref<ChatModel[]>([])
  const loading = ref(true)
  const directoryError = ref('')
  let request: AbortController | undefined

  function keyFor(id: string) {
    if (!identity.value || !id) return ''
    const scope = [...identity.value, scene, id]
    if (courseId) scope.push(courseId.value)
    return 'edu-agent-chat-model:' + JSON.stringify(scope)
  }

  function select(id: ChatModelId) {
    const key = storageKey.value
    if (!key || blockReason(id)) return
    selections.set(key, id)
    try { localStorage.setItem(key, id) } catch { /* The view retains the choice in memory. */ }
  }

  function forget(id: string) {
    const key = keyFor(id)
    if (!key) return
    selections.delete(key)
    try { localStorage.removeItem(key) } catch { /* Storage may be unavailable. */ }
  }

  async function refresh() {
    request?.abort()
    const current = new AbortController()
    request = current
    loading.value = true
    directoryError.value = ''
    models.value = []
    if (!identity.value) {
      directoryError.value = '请登录后选择回答模型'
      loading.value = false
      return
    }
    try {
      const { data } = await client.get<ChatModelDirectory>('/chat/models', {
        params: { scene }, signal: current.signal,
      })
      if (!current.signal.aborted) {
        models.value = data.models.filter(model => isChatModelId(model.id))
      }
    } catch (error) {
      if (!current.signal.aborted) {
        const status = (error as { response?: { status?: number } }).response?.status
        directoryError.value = status === 403 ? '无权使用回答模型' : '模型列表加载失败'
      }
    } finally {
      if (request === current) loading.value = false
    }
  }

  function blockReason(id: ChatModelId) {
    if (loading.value) return '模型加载中'
    if (directoryError.value) return directoryError.value
    if (!models.value.length) return '暂无可用模型'
    const model = models.value.find(item => item.id === id)
    return model?.available ? '' : model?.reason || `${MODEL_NAMES[id]}暂不可用`
  }

  const blocked = computed(() => blockReason(modelId.value))
  watch([identity, () => auth.token], refresh, { immediate: true, flush: 'sync' })
  onUnmounted(() => request?.abort())
  return { modelId, models, loading, blocked, blockReason, select, forget, refresh }
}
