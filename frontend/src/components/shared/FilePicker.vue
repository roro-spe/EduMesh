<template>
  <div>
    <div class="file-drop" :class="{ 'file-drop-active': dragging }" :aria-busy="busy || undefined"
      @dragover.prevent="dragging = !busy" @dragleave="dragging = false" @drop.prevent="onDrop">
      <input ref="input" type="file" :accept="extension" :disabled="busy" hidden @change="onChange" />
      <button ref="choose" class="choose-file" type="button" :disabled="busy"
        :aria-describedby="error ? helpId + ' ' + errorId : helpId" :aria-invalid="Boolean(error)" @click="input?.click()">
        {{ label }}
      </button>
      <p :id="helpId" class="file-help">也可拖放文件。支持 {{ extension }}，最大 {{ maxMib }} MiB。</p>
    </div>
    <div v-if="file" class="file-summary">
      <span>{{ file.name }} · {{ (file.size / 1024 / 1024).toFixed(2) }} MiB</span>
      <button class="remove-file" type="button" :disabled="busy" @click="removeFile">移除</button>
    </div>
    <p v-if="error" :id="errorId" class="file-error" role="alert">{{ error }}</p>
    <div v-if="busy" class="file-progress">
      <progress :value="progress" max="100" aria-label="上传进度" />
      <span role="status">{{ progress === undefined ? '正在处理文件…' : progress >= 100 ? '文件已上传，正在处理…' : '正在上传…' }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, useId } from 'vue'

const props = defineProps<{ extension: string; maxMib: number; label: string; busy?: boolean; progress?: number }>()
const file = defineModel<File | null>({ required: true })
const error = defineModel<string>('error', { default: '' })
const input = ref<HTMLInputElement>()
const choose = ref<HTMLButtonElement>()
const dragging = ref(false)
const id = useId()
const helpId = `${id}-help`
const errorId = `${id}-error`

function focus() {
  choose.value?.focus()
}

function selectFiles(files: FileList | null) {
  if (props.busy || !files?.length) return
  const candidate = files[0]
  let validationError = ''
  if (files.length > 1) validationError = '每次只能上传一个文件。'
  else if (!candidate.name.toLowerCase().endsWith(props.extension.toLowerCase())) validationError = `请选择 ${props.extension} 文件。`
  else if (candidate.size === 0) validationError = '文件为空，请重新选择。'
  else if (candidate.size > props.maxMib * 1024 * 1024) validationError = `文件超过 ${props.maxMib} MiB，请选择更小的文件。`
  error.value = validationError
  file.value = validationError ? null : candidate
}

function onChange(event: Event) {
  const target = event.target as HTMLInputElement
  selectFiles(target.files)
  target.value = ''
}

function onDrop(event: DragEvent) {
  dragging.value = false
  selectFiles(event.dataTransfer?.files ?? null)
}

function removeFile() {
  file.value = null
  error.value = ''
  focus()
}

defineExpose({ focus })
</script>

<style scoped>
.file-drop {
  padding: clamp(12px, 3vw, 20px);
  border: 1px dashed #7386a5;
  border-radius: 14px;
  background: var(--edu-surface);
}
.file-drop-active { border-color: var(--edu-accent); background: var(--edu-soft); }
.choose-file, .remove-file {
  min-height: 44px;
  min-width: 44px;
  padding: 6px 12px;
  border: 1px solid currentColor;
  border-radius: 10px;
  color: var(--edu-accent);
  background: var(--edu-surface);
  cursor: pointer;
}
.remove-file { color: var(--edu-danger); border-color: transparent; }
.choose-file:hover:not(:disabled), .remove-file:hover:not(:disabled) { background: var(--edu-soft); }
.choose-file:disabled, .remove-file:disabled { cursor: not-allowed; opacity: .65; }
.file-help, .file-error, .file-progress { font-size: 13px; line-height: 1.5; }
.file-help { margin: 8px 0 0; color: var(--edu-muted); }
.file-error { margin: 8px 0 0; color: var(--edu-danger); }
.file-summary, .file-progress { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
.file-summary > span { min-width: 0; overflow-wrap: anywhere; }
.file-progress { color: var(--edu-muted); }
.file-progress progress { max-width: 100%; accent-color: var(--edu-accent); }
</style>
