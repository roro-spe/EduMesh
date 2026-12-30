<template>
  <div class="reader">
    <p v-if="forbidden" class="reader-state" role="alert">这门课程未开放或已下架，请返回课程目录。</p>
    <div v-else-if="listing" class="reader-state" role="status"><el-skeleton :rows="4" animated /></div>
    <div v-else-if="listFailed" class="reader-state" role="alert">
      章节目录读取失败。<el-button text @click="listAttempt++">重试</el-button>
    </div>
    <p v-else-if="!chapters.length" class="reader-state">这门课程暂时没有可阅读的章节。</p>
    <div v-else class="reader-grid">
      <nav class="reader-panel" aria-label="章节目录">
        <h2>章节目录</h2>
        <ul class="chapter-list">
          <li v-for="chapter in chapters" :key="chapter.chapter_id">
            <RouterLink :to="{ name: 'courses', query: { course_id: courseId, chapter_id: chapter.chapter_id } }"
              :aria-current="chapter.chapter_id === selected?.chapter_id ? 'true' : undefined">
              {{ chapter.title }}
              <small v-if="progress[chapter.chapter_id] === 'completed'">已完成</small>
            </RouterLink>
          </li>
        </ul>
      </nav>
      <section class="reader-panel" aria-labelledby="chapter-heading">
        <h2 id="chapter-heading">{{ selected?.title || '章节内容' }}</h2>
        <p v-if="!selected" role="status">原文所在的章节已变更，请从目录选择章节。</p>
        <div v-else-if="reading" role="status"><el-skeleton :rows="5" animated /></div>
        <div v-else-if="readFailed" role="alert">
          章节内容读取失败。<el-button text @click="readAttempt++">重试</el-button>
        </div>
        <template v-else-if="body !== null">
          <div class="reader-actions">
            <template v-if="student">
              <label for="chapter-study-progress">{{ selected.title }}进度</label>
              <select id="chapter-study-progress" :value="progress[selected.chapter_id] || 'not_started'" :disabled="savingProgress || progressLoading || progressFailed"
                @change="changeProgress($event)">
                <option value="not_started">未开始</option>
                <option value="in_progress">进行中</option>
                <option value="completed">已完成</option>
              </select>
              <el-button v-if="progressFailed" text @click="progressAttempt++">重试读取进度</el-button>
            </template>
            <RouterLink class="edu-link-pill" :to="{ name: 'qa', query: { course_id: courseId } }">进入课程问答</RouterLink>
          </div>
          <p v-if="quote && !excerpt" class="reader-note" role="status">讲义中已找不到这段引用，可查看当前章节内容。</p>
          <p class="chapter-body"><template v-if="excerpt">{{ excerpt.before }}<mark ref="marked" tabindex="-1">{{ excerpt.match }}</mark>{{ excerpt.after }}</template><template v-else>{{ body }}</template></p>
        </template>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { isAxiosError } from 'axios'
import client from '@/api/client'
import { learningApi, type ProgressStatus } from '@/api/learning'
import { useAuthStore } from '@/stores/auth'

const props = defineProps<{ courseId: string }>()
const route = useRoute()
const auth = useAuthStore()
const student = computed(() => auth.user?.role === 'student')
const path = computed(() => '/qa/courses/' + encodeURIComponent(props.courseId) + '/chapters')
type Chapter = { chapter_id: string; title: string }
const chapters = ref<Chapter[]>([])
const requestedId = computed(() => typeof route.query.chapter_id === 'string' ? route.query.chapter_id : '')
const selected = computed(() => requestedId.value
  ? chapters.value.find(chapter => chapter.chapter_id === requestedId.value)
  : chapters.value[0])
const forbidden = ref(false)
const listing = ref(false)
const listFailed = ref(false)
const listAttempt = ref(0)
const reading = ref(false)
const readFailed = ref(false)
const readAttempt = ref(0)
const body = ref<string | null>(null)
const quote = ref('')
const marked = ref<HTMLElement>()
const progress = ref<Record<string, ProgressStatus>>({})
const progressLoading = ref(false)
const progressFailed = ref(false)
const progressAttempt = ref(0)
const savingProgress = ref(false)

const excerpt = computed(() => {
  if (body.value === null || !quote.value) return null
  const start = body.value.indexOf(quote.value)
  if (start < 0) return null
  return { before: body.value.slice(0, start), match: quote.value, after: body.value.slice(start + quote.value.length) }
})

function unavailable(reason: unknown) {
  return isAxiosError(reason) && [401, 403, 404].includes(reason.response?.status ?? 0)
}

watch([path, listAttempt], async ([url], _, onCleanup) => {
  const request = new AbortController()
  onCleanup(() => request.abort())
  forbidden.value = false
  listFailed.value = false
  listing.value = true
  chapters.value = []
  try {
    const { data } = await client.get<{ items: Chapter[] }>(url, { signal: request.signal })
    if (!request.signal.aborted) chapters.value = data.items
  } catch (reason) {
    if (!request.signal.aborted) {
      forbidden.value = unavailable(reason)
      listFailed.value = !forbidden.value
    }
  } finally {
    if (!request.signal.aborted) listing.value = false
  }
}, { immediate: true })

watch([selected, readAttempt, () => route.fullPath], async ([chapter], _, onCleanup) => {
  const request = new AbortController()
  onCleanup(() => request.abort())
  body.value = null
  quote.value = ''
  readFailed.value = false
  reading.value = Boolean(chapter)
  if (!chapter) return
  const citation = history.state?.courseCitation
  quote.value = citation?.courseId === props.courseId && citation?.chapterId === chapter.chapter_id
    && typeof citation?.quote === 'string' ? citation.quote : ''
  try {
    const { data } = await client.get<{ content: string }>(path.value + '/content', {
      params: { chapter_id: chapter.chapter_id }, signal: request.signal,
    })
    if (request.signal.aborted) return
    body.value = data.content
    reading.value = false
    await nextTick()
    if (!request.signal.aborted && marked.value) {
      marked.value.focus({ preventScroll: true })
      marked.value.scrollIntoView({ block: 'center' })
    }
  } catch (reason) {
    if (request.signal.aborted) return
    if (unavailable(reason)) {
      forbidden.value = true
      chapters.value = []
    } else readFailed.value = true
  } finally {
    if (!request.signal.aborted) reading.value = false
  }
}, { immediate: true })

watch([() => props.courseId, student, progressAttempt], async ([id, isStudent], _, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  progress.value = {}
  progressFailed.value = false
  progressLoading.value = isStudent
  if (!isStudent) return
  try {
    const { data } = await learningApi.progress(id)
    if (current) progress.value = Object.fromEntries(data.items.map(row => [row.chapter_id, row.status]))
  } catch {
    if (current) progressFailed.value = true
  } finally {
    if (current) progressLoading.value = false
  }
}, { immediate: true })

async function changeProgress(event: Event) {
  const chapter = selected.value
  if (!chapter || savingProgress.value || !student.value) return
  const input = event.target as HTMLSelectElement
  const status = input.value as ProgressStatus
  savingProgress.value = true
  try {
    await learningApi.updateProgress(props.courseId, chapter.chapter_id, status)
    progress.value[chapter.chapter_id] = status
    ElMessage.success('章节进度已保存')
  } catch (reason) {
    input.value = progress.value[chapter.chapter_id] || 'not_started'
    if (unavailable(reason)) {
      forbidden.value = true
      chapters.value = []
      body.value = null
    } else ElMessage.error('章节进度保存失败，请重试')
  } finally {
    savingProgress.value = false
  }
}
</script>

<style scoped>
.reader-grid { display: grid; grid-template-columns: minmax(205px, 1fr) minmax(0, 3fr); gap: 14px; align-items: start; }
.reader-panel, .reader-state { padding: 16px; min-width: 0; border: 1px solid var(--edu-border); border-radius: 14px; background: var(--edu-surface); }
.reader-panel h2 { margin: 0 0 12px; overflow-wrap: anywhere; }
.chapter-list { display: grid; gap: 4px; margin: 0; padding: 2px; list-style: none; max-height: 65vh; overflow: auto; }
.chapter-list a { display: flex; gap: 6px; flex-direction: column; justify-content: center; min-height: 44px; padding: 5px 8px; border-radius: 7px; color: var(--edu-ink); overflow-wrap: anywhere; text-decoration: none; }
.chapter-list a[aria-current], .chapter-list a:hover { background: var(--edu-soft); color: var(--edu-accent); }
.chapter-list a:focus-visible, .reader-actions a:focus-visible { outline: 2px solid var(--edu-accent); }
.chapter-list small, .reader-note { color: var(--edu-muted); }
.reader-actions { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; }
.reader-actions select { height: 44px; min-height: 44px; font: inherit; padding: 0 12px; line-height: 42px; }
.reader-actions a { display: inline-flex; align-items: center; min-height: 44px; color: var(--edu-accent); }
.chapter-body { margin: 12px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; font-size: 16px; line-height: 1.7; }
.chapter-body mark { border-radius: 3px; background: #fff2c5; color: #572400; }
@media (max-width: 680px) {
  .reader-grid { grid-template-columns: minmax(0, 1fr); }
  .chapter-list { max-height: 35vh; }
}
</style>
