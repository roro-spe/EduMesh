<template>
  <div class="knowledge-page">
    <header class="page-intro">
      <span class="intro-icon" aria-hidden="true"><img src="@/assets/tool-course.svg" alt="" /></span>
      <div>
        <h1>知识补充</h1>
        <p>处理课程问答未命中知识库的问题：审核并补充答案写入知识库，或忽略不收录。</p>
      </div>
    </header>

    <el-card class="pending-card" shadow="never">
      <template #header>
        <div class="card-heading">
          <div>
            <h2>待补充问题 <span v-if="!failed && !loading">{{ items.length >= 100 ? '至少 ' : '已加载 ' }}{{ items.length }} 条</span></h2>

          </div>
          <el-button :icon="Refresh" :loading="loading" aria-label="刷新待补充问题" @click="load">刷新</el-button>
        </div>
      </template>
      <div v-if="failed" class="load-error" role="alert">
        暂时无法加载待补充问题，请重试。
        <el-button text type="primary" :loading="loading" @click="load">重试</el-button>
      </div>
      <p v-if="!failed && !loading && !items.length" class="empty-note">
        暂无待补充问题。课程问答找不到可靠依据时，问题会出现在这里。
      </p>
      <p v-if="!failed && items.length >= 100" class="limit-note">已加载 100 条问题，可能还有更多待处理。</p>
      <div v-if="!failed && items.length" class="question-filters">
        <label>搜索已加载的问题<input v-model="search" type="search" placeholder="输入问题中的关键词" /></label>
        <label>检索置信度
          <select v-model="confidenceFilter">
            <option value="all">全部</option>
            <option value="low">低于 50%</option>
            <option value="high">50% 及以上</option>
            <option value="unknown">暂无数据</option>
          </select>
        </label>
      </div>
      <div v-if="loading" class="empty-note" role="status"><el-skeleton :rows="4" animated /></div>
      <template v-else-if="!failed && items.length">
        <p class="confidence-explanation">置信度反映问题与检索结果的匹配程度。</p>
        <p class="results-count" role="status">显示 {{ filteredItems.length }} / {{ items.length }} 条已加载问题</p>
        <p v-if="!filteredItems.length" class="empty-note">暂无匹配问题，请调整搜索词或置信度筛选。</p>
        <article v-for="item in filteredItems" :key="item.id" class="question-item">
          <div class="question-copy">
            <p>{{ expanded.has(item.id) ? item.question : questionPreview(item.question) }}</p>
            <button v-if="questionPreview(item.question) !== item.question" type="button" class="expand-question"
              :aria-expanded="expanded.has(item.id)" @click="toggleQuestion(item.id)">
              {{ expanded.has(item.id) ? '收起问题' : '展开完整问题' }}
            </button>
          </div>
          <span class="confidence">
            置信度 <strong>{{ formatConfidence(item.confidence) }}</strong>
            <progress v-if="typeof item.confidence === 'number' && Number.isFinite(item.confidence)" :value="item.confidence" max="1" aria-label="检索置信度" />
          </span>
          <el-button type="primary" @click="select(item)">补充答案</el-button>
        </article>
      </template>
    </el-card>

    <el-dialog v-model="open" destroy-on-close class="knowledge-editor" title="补充知识库答案" :close-on-click-modal="false" :before-close="close">
      <p class="dialog-label">待补充问题</p>
      <p class="dialog-question">{{ selected?.question }}</p>
      <el-form label-position="top">
        <el-form-item label="审核后的答案">
          <el-input v-model="answer" type="textarea" :rows="5" maxlength="1000" show-word-limit placeholder="填写可写入知识库的审核答案" />
        </el-form-item>
        <details class="optional-settings">
          <summary>可选设置</summary>
          <el-form-item label="课程 ID">
            <el-input v-model="courseId" maxlength="64" placeholder="限定后续检索的课程范围" />
            <p class="field-help">留空则不关联具体课程。</p>
          </el-form-item>
        </details>
      </el-form>
      <p v-if="!answer.trim()" class="dialog-hint">填写审核后的答案后才能写入知识库；也可以选择忽略此问题。</p>
      <template #footer>
        <el-button :disabled="saving" @click="decide('dismissed')">忽略此问题</el-button>
        <el-button type="primary" :loading="saving" :disabled="!answer.trim()" @click="decide('resolved')">确认收录</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import client from '@/api/client'

interface PendingQuestion {
  id: string
  question: string
  confidence: number | null
}

const items = ref<PendingQuestion[]>([])
const route = useRoute()
const router = useRouter()
const selected = ref<PendingQuestion | null>(null)
const loading = ref(false)
const failed = ref(false)
const open = ref(false)
const saving = ref(false)
const answer = ref('')
const courseId = ref('')
const search = ref('')
const confidenceFilter = ref('all')
const expanded = ref(new Set<string>())
const filteredItems = computed(() => {
  const keyword = search.value.trim().toLocaleLowerCase()
  return items.value.filter(item => {
    if (!item.question.toLocaleLowerCase().includes(keyword)) return false
    const confidence = item.confidence
    const known = typeof confidence === 'number' && Number.isFinite(confidence)
    switch (confidenceFilter.value) {
      case 'low': return known && Math.round(confidence * 100) < 50
      case 'high': return known && Math.round(confidence * 100) >= 50
      case 'unknown': return !known
      default: return true
    }
  })
})

function questionPreview(question: string) {
  const characters = Array.from(question)
  return characters.length > 100 ? characters.slice(0, 100).join('') + '…' : question
}

function toggleQuestion(id: string) {
  if (expanded.value.has(id)) expanded.value.delete(id)
  else expanded.value.add(id)
}

function formatConfidence(value: number | null) {
  return typeof value === 'number' && Number.isFinite(value) ? Math.round(value * 100) + '%' : '暂无数据'
}

async function load() {
  if (loading.value) return
  loading.value = true
  failed.value = false
  try {
    const { data } = await client.get<{ items: PendingQuestion[] }>('/knowledge/pending')
    items.value = data.items
    const id = typeof route.query.pending_id === 'string' ? route.query.pending_id : ''
    if (id) {
      const item = data.items.find(item => String(item.id) === id)
      if (item) select(item)
      else ElMessage.info('该问题已处理或不在当前待办列表中')
      const query = { ...route.query }
      delete query.pending_id
      await router.replace({ query })
    }
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

function select(row: PendingQuestion) {
  selected.value = row
  answer.value = ''
  courseId.value = ''
  open.value = true
}

async function mayDiscard() {
  if (saving.value) return false
  if (!answer.value.trim() && !courseId.value.trim()) return true
  try {
    await ElMessageBox.confirm('关闭后当前填写的内容不会保存，确认关闭？', '放弃填写内容？', {
      type: 'warning', confirmButtonText: '确认关闭', cancelButtonText: '继续填写',
    })
    return true
  } catch {
    return false
  }
}

async function close(done: () => void) {
  if (await mayDiscard()) done()
}

onBeforeRouteLeave(async () => !open.value || await mayDiscard())
watch(() => route.query.pending_id, id => {
  if (!open.value && typeof id === 'string' && id) void load()
})

async function decide(action: 'resolved' | 'dismissed') {
  if (!selected.value || saving.value || (action === 'resolved' && !answer.value.trim())) return
  if (action === 'dismissed') {
    try {
      await ElMessageBox.confirm('忽略后该问题不会写入知识库，并从待补充列表移除。', '忽略此问题？', {
        type: 'warning', confirmButtonText: '确认忽略', cancelButtonText: '取消',
      })
    } catch { return }
  } else {
    try {
      await ElMessageBox.confirm('答案将写入知识库，供后续课程问答检索。', '确认收录答案？', {
        type: 'warning', confirmButtonText: '确认收录', cancelButtonText: '继续编辑',
      })
    } catch { return }
  }
  if (saving.value || !selected.value) return
  try {
    saving.value = true
    await client.post('/knowledge/pending/' + selected.value.id + '/decision', {
      action, answer: answer.value.trim(), course_id: courseId.value.trim(),
    })
    open.value = false
    ElMessage.success(action === 'resolved' ? '已补充到知识库' : '已忽略此问题')
    await load()
  } catch (error: any) {
    if (error?.response?.status === 409) {
      open.value = false
      ElMessage.info('该问题已被处理，正在刷新列表')
      await load()
    }
    // 由共用 HTTP 客户端显示接口错误，保留编辑内容。
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.knowledge-page { max-width: 1200px; margin: 0 auto; }
.page-intro { margin: 3px 0 24px; display: flex; align-items: center; gap: 16px; }
.intro-icon { flex: none; display: grid; place-items: center; width: 72px; height: 72px; border-radius: 18px; background: #e4fbf6; }
.intro-icon img { width: 60px; height: 60px; object-fit: contain; }
.page-intro h1 { margin: 0; font-size: clamp(27px, 4vw, 36px); line-height: 1.2; }
.page-intro p { margin: 8px 0 0; color: var(--edu-muted); line-height: 1.6; }
.pending-card { border: 1px solid #dce6fa; }
.card-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.card-heading h2 { margin: 0; font-size: 18px; line-height: 1.4; }
.card-heading h2 span { color: var(--edu-muted); font-size: 13px; font-weight: 400; }
.card-heading p { margin: 6px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.6; }
.load-error { margin: 4px 0 12px; color: var(--edu-danger); font-size: 14px; line-height: 1.7; }
.empty-note { margin: 0 0 12px; padding: 10px 12px; border-radius: 10px; background: var(--edu-soft); color: var(--edu-muted); font-size: 13px; line-height: 1.65; }
.limit-note { margin: 0 0 10px; color: #8a5200; font-size: 13px; line-height: 1.6; }
.dialog-label { margin: 0 0 4px; color: var(--edu-muted); font-size: 12px; font-weight: 600; }
.dialog-question { margin: 0 0 16px; font-size: 15px; font-weight: 600; line-height: 1.7; overflow-wrap: anywhere; }
.field-help { margin: 6px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.55; }
.dialog-hint { margin: 0 0 8px; color: var(--edu-muted); font-size: 13px; line-height: 1.6; }
:global(.knowledge-editor.el-dialog) { width: min(600px, calc(100vw - 32px)); }
.optional-settings summary { display: list-item; align-content: center; min-height: 44px; cursor: pointer; color: #087a79; font-weight: 650; }
:deep(.el-dialog__body) { overflow-wrap: anywhere; }
:deep(.el-dialog__footer) { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.question-filters { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 12px; margin-bottom: 12px; }
.question-filters label { display: grid; gap: 4px; min-width: 0; color: #526580; font-size: 14px; }
.question-filters label:first-child { flex: 1 1 220px; }
.question-filters input, .question-filters select { box-sizing: border-box; width: 100%; height: 44px; min-height: 44px; border: 1px solid #c9d6ee; border-radius: 10px; color: #12254b; background-color: white; }
.question-filters input { padding: 0 12px; }
.question-filters select { min-width: 160px; padding: 0 12px; line-height: 42px; }
.confidence progress { display: block; width: 100%; height: 7px; margin-top: 3px; accent-color: #087a79; }
.confidence-explanation, .results-count { margin: 0 0 8px; color: #526580; font-size: 13px; }
.question-item { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; align-items: center; gap: 10px; padding: 12px 0; border-top: 1px solid var(--edu-border); overflow-wrap: anywhere; }
.question-item p { margin: 0; white-space: pre-wrap; }
.question-item .el-button, .card-heading .el-button, .load-error .el-button { min-height: 44px; }
.expand-question { min-height: 44px; border: 0; padding: 0 4px; background: none; color: var(--edu-accent); text-decoration: underline; cursor: pointer; }
.confidence { padding: 5px 8px; border-radius: 8px; background: #e6f6f3; color: #087a79; font-size: 13px; }
@media (max-width: 767px) {
  :global(.knowledge-editor.el-dialog) { display: flex; flex-direction: column; width: 100%; height: 100dvh; margin: 0; border-radius: 0; }
  :global(.knowledge-editor .el-dialog__body) { min-height: 0; flex: 1; overflow: auto; }
  :global(.knowledge-editor .el-dialog__footer) { display: flex; flex-wrap: wrap; gap: 8px; padding-bottom: max(12px, env(safe-area-inset-bottom)); }
  :global(.knowledge-editor .el-dialog__footer .el-button) { min-height: 44px; margin-left: 0; }
  .question-item { grid-template-columns: minmax(0, 1fr) auto; }
  .question-copy { grid-column: 1 / -1; }
  .confidence { justify-self: start; }
  .question-filters label { flex-basis: 100%; }
  .page-intro { gap: 12px; }
  .intro-icon { width: 54px; height: 54px; border-radius: 14px; }
  .intro-icon img { width: 48px; height: 48px; }
  .page-intro h1 { font-size: 24px; }
  .page-intro p { font-size: 13px; }
  .card-heading { flex-wrap: wrap; }
}
</style>
