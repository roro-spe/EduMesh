
<template>
  <form class="composer" @submit.prevent="send">
    <div v-if="feedback" class="feedback" :class="{ stopped: feedback.stopped }" :role="feedback.stopped ? 'status' : 'alert'">
      <span>{{ feedback.notice }}</span>
      <div class="retry-controls">
        <p v-if="feedback.payload.model_id !== modelId" class="retry-model">
          重试将使用{{ MODEL_NAMES[feedback.payload.model_id] }}{{ feedback.payload.model_id === 'auto' ? '（可能使用云模型）' : '' }}
        </p>
        <button type="button" class="retry-button" :disabled="busy || Boolean(blocked || retryBlocked)" @click="emit('retry')">重试这条消息</button>
        <span v-if="retryBlocked">{{ retryBlocked }}</span>
      </div>
    </div>
    <textarea
      ref="textareaEl" v-model="draft" :aria-label="label" :placeholder="placeholder"
      :aria-describedby="status || modelBlocked ? hintId + ' ' + shortcutId : shortcutId"
      rows="2" maxlength="2000" @keydown="handleKeydown"
    />
    <span :id="shortcutId" class="keyboard-shortcut">Enter 发送，Shift+Enter 换行</span>
    <div class="actions">
      <div class="options"><slot /></div>
      <div v-if="status || modelBlocked || retryBlocked" class="status-line">
        <p v-if="status || modelBlocked" :id="hintId" class="hint" role="status">{{ status || modelBlocked }}</p>
        <button v-if="(modelBlocked || retryBlocked) && !modelsLoading && !busy" type="button" class="retry-button refresh-models"
          @click="emit('refreshModels')">刷新模型列表</button>
      </div>
      <select v-model="modelId" class="model-select" aria-label="回答模型"
        :aria-describedby="status || modelBlocked ? hintId : undefined" :disabled="busy || modelsLoading || !models.length">
        <option v-if="!models.some(model => model.id === modelId)" :value="modelId" disabled>
          {{ modelsLoading ? '模型加载中' : MODEL_NAMES[modelId] }}
        </option>
        <option v-for="model in models" :key="model.id" :value="model.id" :disabled="!model.available"
          :title="model.reason ?? undefined">
          {{ model.name }}{{ !model.available && model.id !== modelId ? ' · ' + (model.reason || '暂不可用') : '' }}
        </option>
      </select>
      <el-button v-if="generating" native-type="button" class="send-button" @click="emit('stop')">停止生成</el-button>
      <el-button v-else native-type="submit" type="primary" class="send-button" title="Enter 发送 · Shift+Enter 换行"
        :disabled="busy || Boolean(blocked || modelBlocked) || !draft.trim()">发送</el-button>
    </div>
  </form>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { MODEL_NAMES, type ChatModel, type ChatModelId } from '@/composables/useChatModels'

const draft = defineModel<string>({ required: true })
const modelId = defineModel<ChatModelId>('modelId', { required: true })
const props = defineProps<{
  label: string
  placeholder: string
  generating: boolean
  busy: boolean
  blocked?: string
  modelBlocked?: string
  retryBlocked?: string
  models: ChatModel[]
  modelsLoading: boolean
  feedback?: { notice: string; stopped: boolean; payload: { model_id: ChatModelId } }
}>()
const emit = defineEmits<{ send: []; stop: []; retry: []; refreshModels: [] }>()
const hintId = `composer-hint-${Math.random().toString(36).slice(2, 8)}`
const shortcutId = hintId + '-shortcut'
const textareaEl = ref<HTMLTextAreaElement | null>(null)
const status = computed(() => props.blocked || (props.generating ? '正在生成' : props.busy ? '另一会话正在回答' : ''))
defineExpose({ focus: () => textareaEl.value?.focus() })

function resizeTextarea() {
  const el = textareaEl.value
  if (!el) return
  const scroll = el.scrollTop
  el.style.height = '0px'
  el.style.height = `${el.scrollHeight}px`
  el.scrollTop = scroll
}

watch(() => draft.value, () => nextTick(resizeTextarea))
onMounted(() => {
  resizeTextarea()
  window.addEventListener('resize', resizeTextarea)
})
onUnmounted(() => window.removeEventListener('resize', resizeTextarea))

function send() {
  if (!props.busy && !props.blocked && !props.modelBlocked && draft.value.trim()) emit('send')
}

function handleKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229 || event.key !== 'Enter' || event.shiftKey) return
  if (props.busy || props.blocked || props.modelBlocked) return
  event.preventDefault()
  send()
}
</script>

<style scoped>
.composer {
  width: min(100% - 24px, 920px); box-sizing: border-box; align-self: center; flex: none;
  margin: 10px 0 max(10px, env(safe-area-inset-bottom));
  padding: 12px clamp(12px, 2vw, 18px) 10px;
  border: 1px solid #9caeff; border-radius: 20px; background: var(--edu-surface);
  box-shadow: 0 8px 24px #345cde12;
  transition: border-color .15s, box-shadow .15s;
}
.composer:focus-within { border-color: var(--edu-accent); box-shadow: 0 0 0 4px rgba(52, 92, 222, .12), 0 8px 24px #345cde1a; }
textarea {
  display: block; width: 100%; box-sizing: border-box; resize: none; min-height: 44px; max-height: 120px; overflow-y: auto;
  padding: 4px 2px; border: 0; border-radius: 0;
  background: transparent; color: var(--edu-ink); font-size: 16px; line-height: 1.55;
  outline: none; box-shadow: none;
}
textarea::placeholder { color: var(--edu-muted); }
.keyboard-shortcut {
  display: block; margin-top: 2px; padding: 0 2px; color: var(--edu-muted); font-size: 11.5px; opacity: .78;
}
@media (max-width: 760px) {
  .keyboard-shortcut { display: none; }
}
.actions { display: flex; align-items: center; justify-content: flex-end; gap: 8px; margin-top: 4px; }
.options { margin-right: auto; }
.options:empty { display: none; }
.status-line { display: flex; align-items: center; flex-wrap: wrap; gap: 0 8px; min-width: 0; }
.hint { min-width: 0; margin: 0; color: var(--edu-muted); font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; }
.model-select {
  flex: none; width: 156px; height: 44px; min-height: 44px; box-sizing: border-box; padding: 0 10px 0 12px;
  color: var(--edu-ink); font: inherit; font-size: 13.5px; line-height: 42px;
  border: 1px solid var(--edu-border); border-radius: 10px; background-color: var(--edu-surface); cursor: pointer;
}
.model-select:not(:disabled):hover { background: #f5f8ff; }
.model-select:focus-visible { outline: 2px solid #345cde; outline-offset: 2px; }
.model-select:disabled { background: #f3f5f8; color: var(--edu-muted); cursor: default; }
.send-button { flex: none; min-height: 44px; min-width: 84px; margin: 0; }
.feedback { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 4px 12px; margin-bottom: 8px; padding: 6px 10px; border-radius: 8px; background: #fff1ec; color: #8d2e1f; font-size: 13px; }
.feedback.stopped { background: var(--edu-soft); color: var(--edu-ink); }
.retry-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 0 8px; }
.retry-model { margin: 0; }
.retry-button { border: 0; background: transparent; color: inherit; min-height: 44px; padding: 4px 0; text-decoration: underline; text-underline-offset: 3px; cursor: pointer; }
.retry-button:disabled { opacity: .65; cursor: default; }
.refresh-models { color: var(--edu-accent); font-size: 12px; }
@media (max-width: 760px) {
  .composer { width: calc(100% - 16px); margin: 6px 0 max(6px, env(safe-area-inset-bottom)); border-radius: 16px; padding: 6px 8px 4px; }
  textarea { max-height: 96px; }
  .send-button { min-width: 76px; }
}
@media (max-width: 560px) {
  .actions { flex-wrap: wrap; row-gap: 0; }
  .options, .status-line { flex-basis: 100%; }
  .hint { padding: 4px 0; }
}
@media (prefers-reduced-motion: reduce) {
  .composer { transition: none; }
}
</style>
