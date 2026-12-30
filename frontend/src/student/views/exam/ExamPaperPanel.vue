<template>
  <section class="paper-panel" aria-labelledby="exam-paper-heading">
    <h2 id="exam-paper-heading">{{ paper?.title || '老师发布的试卷' }}</h2>
    <p v-if="loading" role="status">正在读取试卷…</p>
    <p v-else-if="error" role="alert">{{ error }} <button type="button" @click="load(paperId)">重试</button></p>
    <template v-else-if="paper">
      <p v-if="paper.description" class="paper-text">{{ paper.description }}</p>
      <button v-if="paper.paper_filename" type="button" :disabled="downloading" @click="download">
        下载 PDF 卷面
      </button>
      <p v-if="downloadError" role="alert">{{ downloadError }}</p>
      <details v-if="paper.questions.length" open>
        <summary>查看题目 · {{ paper.questions.length }} 题</summary>
        <ul class="paper-questions">
          <li v-for="question in paper.questions" :key="question.question_no">
            <strong>第 {{ question.question_no }} 题 · {{ question.score }} 分</strong>
            <p class="paper-text">{{ question.content }}</p>
          </li>
        </ul>
      </details>
      <p v-else-if="!paper.paper_filename">请使用老师另行提供的卷面作答。</p>
    </template>
    <ul v-else-if="items.length" class="paper-catalog">
      <li v-for="item in items" :key="item.id">
        <RouterLink :to="{ name: 'exam', query: { exam_id: item.id } }">{{ item.title }}</RouterLink>
      </li>
    </ul>
    <p v-else>老师暂未在此发布试卷。也可以使用老师分享的链接。</p>
  </section>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { examApi, type CatalogPaper, type StudentPaper } from '@/student/api/exam'
import { downloadExamPdf } from '@/api/examPdf'

const props = defineProps<{ paperId?: string }>()
const paper = ref<StudentPaper>()
const items = ref<CatalogPaper[]>([])
const error = ref('')
const downloadError = ref('')
const loading = ref(false)
const downloading = ref(false)
let serial = 0

async function load(id?: string) {
  const stamp = ++serial
  loading.value = true
  error.value = ''
  downloadError.value = ''
  paper.value = undefined
  try {
    if (id) {
      const { data } = await examApi.paper(id)
      if (stamp === serial) paper.value = data
    } else {
      const { data } = await examApi.catalog()
      if (stamp === serial) items.value = data.items
    }
  } catch {
    if (stamp === serial) error.value = '暂时无法读取试卷。'
  } finally {
    if (stamp === serial) loading.value = false
  }
}

async function download() {
  if (!paper.value?.paper_filename || downloading.value) return
  const { id, paper_filename } = paper.value
  downloading.value = true
  downloadError.value = ''
  try { await downloadExamPdf(id, paper_filename) }
  catch { downloadError.value = '下载失败，请重试。' }
  finally { downloading.value = false }
}

watch(() => props.paperId, load, { immediate: true })
onBeforeUnmount(() => { serial++ })
</script>

<style scoped>
.paper-panel { margin-bottom: 14px; padding: 16px 20px; color: var(--edu-ink); border: 1px solid var(--edu-border); background: var(--edu-surface); border-radius: 14px; }
h2 { margin: 0 0 8px; font-size: 20px; }
.paper-text { white-space: pre-wrap; overflow-wrap: anywhere; }
.paper-catalog { display: grid; gap: 8px; padding: 0; margin: 0; list-style: none; }
.paper-questions { margin: 0; padding: 0; list-style: none; }
.paper-catalog a { display: inline-flex; align-items: center; min-height: 42px; color: var(--edu-accent); }
summary { cursor: pointer; padding: 10px 0; }
button { font: inherit; padding: 8px; border: 1px solid var(--edu-border); border-radius: 7px; background: var(--edu-surface); color: var(--edu-accent); cursor: pointer; }
</style>
