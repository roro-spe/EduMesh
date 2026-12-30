<template>
  <section class="workflow-card" aria-label="助手任务编排">
    <header><div><strong>任务编排</strong><span>{{ workflow.workflow_id }}</span></div><el-button text :loading="loading" @click="load">刷新状态</el-button></header>
    <p v-if="loading && !drafts.length" role="status">正在读取任务状态…</p>
    <p v-else-if="error" class="error" role="alert">任务状态读取失败。<el-button text @click="load">重试</el-button></p>
    <ol v-else class="workflow-steps">
      <li v-for="step in orderedSteps" :key="step.id">
        <div class="step-heading"><strong>第 {{ step.step }} 步 · {{ actionLabel(step.action_type) }}</strong><span>{{ statusLabel(draftFor(step.id)?.status) }}</span></div>
        <p v-if="dependencyLabel(draftFor(step.id))" class="muted">前置步骤：{{ dependencyLabel(draftFor(step.id)) }}</p>
        <div v-if="draftFor(step.id)" class="draft-body">
          <p v-if="sourceText(draftFor(step.id)?.source)" class="muted">
            {{ step.action_type === 'study_plan' ? '计划依据' : '来源' }} · {{ sourceText(draftFor(step.id)?.source) }}
          </p>
          <template v-if="editable(draftFor(step.id)!)">
            <el-form label-position="top" class="payload-form">
              <el-form-item v-for="field in fieldsFor(draftFor(step.id)!)" :key="field.key" :label="fieldLabel(field.key)" :error="fieldError(field)">
                <div v-if="field.kind === 'tasks'" class="plan-edit">
                  <div v-for="(task, index) in field.tasks" :key="index" class="plan-row">
                    <input v-model="task.title" required :aria-invalid="!task.title.trim()" :aria-label="'第 ' + (index + 1) + ' 项任务标题'" maxlength="200" :disabled="busyId === step.id" />
                    <input type="date" :value="task.dueAt.slice(0, 10)" :aria-label="'第 ' + (index + 1) + ' 项截止日期'"
                      :disabled="busyId === step.id" @change="task.dueAt = ($event.target as HTMLInputElement).value" />
                    <el-button text :aria-label="'移除第 ' + (index + 1) + ' 项任务'" :disabled="busyId === step.id" @click="field.tasks.splice(index, 1)">移除</el-button>
                  </div>
                  <el-button text :disabled="busyId === step.id || field.tasks.length >= 12" @click="field.tasks.push({ title: '', dueAt: '', original: {} })">添加任务</el-button>
                </div>
                <el-input v-else-if="field.kind === 'text' || field.kind === 'list'" v-model="field.value" :type="field.key === 'content' || field.kind === 'list' ? 'textarea' : 'text'" :rows="field.key === 'content' ? 5 : field.kind === 'list' ? 4 : 2" :placeholder="field.kind === 'list' ? '每行一项练习题' : ''" :disabled="busyId === draftFor(step.id)?.id" />
                <el-input-number v-else-if="field.kind === 'number'" v-model="field.numberValue" :min="1" :max="step.action_type === 'retest' ? 5 : 50" :disabled="busyId === draftFor(step.id)?.id" />
                <el-switch v-else-if="field.kind === 'boolean'" v-model="field.booleanValue" :disabled="busyId === draftFor(step.id)?.id" />
                <el-input v-else v-model="field.value" type="textarea" :rows="2" :disabled="busyId === draftFor(step.id)?.id" />
              </el-form-item>
              <p v-if="!fieldsFor(draftFor(step.id)!).length" class="muted">此步骤没有可编辑字段。</p>
            </el-form>
          </template>
          <dl v-else class="payload-readonly"><template v-for="item in visiblePayload(draftFor(step.id)!)" :key="item.key"><dt>{{ fieldLabel(item.key) }}</dt>
            <dd v-if="item.key === 'tasks'"><ol><li v-for="(task, index) in planTasks(item.value)" :key="index">{{ task.title }}<span v-if="task.dueAt"> · {{ task.dueAt.slice(0, 10) }}</span></li></ol></dd>
            <dd v-else>{{ readable(item.value) }}</dd>
          </template></dl>
          <div v-if="draftFor(step.id)?.result" class="result" :class="{ error: draftFor(step.id)?.status === 'failed' }">
            <p>执行结果：{{ resultMessage(draftFor(step.id)?.result) }}</p>
            <ol v-if="resultQuestions(draftFor(step.id)?.result).length"><li v-for="(question, index) in resultQuestions(draftFor(step.id)?.result)" :key="index">{{ question }}</li></ol>
            <RouterLink v-if="resultUrl(draftFor(step.id)?.result)?.startsWith('/')" :to="resultUrl(draftFor(step.id)?.result)!">打开执行结果 →</RouterLink>
            <a v-else-if="resultUrl(draftFor(step.id)?.result)" :href="resultUrl(draftFor(step.id)?.result)" target="_blank" rel="noopener noreferrer">打开执行结果 →</a>
          </div>
          <div v-if="editable(draftFor(step.id)!)" class="draft-actions">
            <el-button :disabled="!!busyId || hasErrors(draftFor(step.id)!)" :loading="busyId === draftFor(step.id)?.id" @click="save(draftFor(step.id)!)">保存修改</el-button>
            <el-button type="primary" :disabled="!!busyId || hasErrors(draftFor(step.id)!)" :loading="busyId === draftFor(step.id)?.id" @click="confirm(draftFor(step.id)!)">{{ draftFor(step.id)?.status === 'failed' ? '修订并重试' : '确认并执行' }}</el-button>
            <el-button :disabled="busyId === draftFor(step.id)?.id" @click="cancel(draftFor(step.id)!)">取消此步骤</el-button>
          </div>
        </div>
        <p v-else class="muted">未找到对应草稿。</p>
      </li>
    </ol>
    <nav v-if="workflow.links.length" class="workflow-links" aria-label="关联业务页面">
      <strong>关联页面</strong>
      <template v-for="link in workflow.links" :key="link.url + link.label">
        <RouterLink v-if="link.url.startsWith('/')" :to="link.url">{{ link.label }} →</RouterLink>
        <a v-else :href="link.url" target="_blank" rel="noopener noreferrer">{{ link.label }} →</a>
      </template>
    </nav>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElInputNumber, ElMessage, ElSwitch } from 'element-plus'
import 'element-plus/es/components/input-number/style/css'
import 'element-plus/es/components/switch/style/css'
import { assistantApi, type AssistantDraft } from '@/student/api/assistant'
import type { AssistantWorkflow } from '@/api/assistant'

const props = defineProps<{ workflow: AssistantWorkflow }>()
const drafts = ref<AssistantDraft[]>([])
const loading = ref(false), error = ref(false), busyId = ref('')
type PlanTask = { title: string; dueAt: string; original: Record<string, unknown> }
type Field = { key: string; kind: 'text' | 'number' | 'boolean' | 'list' | 'tasks'; value: string; numberValue: number; booleanValue: boolean; tasks: PlanTask[] }
const fieldState = reactive<Record<string, Field[]>>({})
const orderedSteps = computed(() => [...props.workflow.steps].sort((a, b) => a.step - b.step))

function planTasks(value: unknown): PlanTask[] {
  if (!Array.isArray(value)) return []
  return value.map(task => {
    const original = typeof task === 'object' && task ? { ...task } : {}
    return {
      title: typeof original.title === 'string' ? original.title : String(task ?? ''),
      dueAt: typeof original.due_at === 'string' ? original.due_at : '',
      original,
    }
  })
}

function rebuildFields(draft: AssistantDraft) {
  const key = draft.id
  fieldState[key] = Object.entries(draft.payload || {}).filter(([name, value]) => name !== 'source' && (value === null || ['string', 'number', 'boolean'].includes(typeof value) || (name === 'tasks' && Array.isArray(value)) || (name === 'questions' && Array.isArray(value))))
    .map(([name, value]) => ({
      key: name,
      kind: name === 'tasks' ? 'tasks' : name === 'questions' ? 'list' : typeof value === 'number' ? 'number' : typeof value === 'boolean' ? 'boolean' : 'text',
      value: name === 'questions' && Array.isArray(value) ? value.map(String).join('\n') : value == null ? '' : String(value),
      tasks: name === 'tasks' ? planTasks(value) : [],
      numberValue: typeof value === 'number' ? value : 0, booleanValue: Boolean(value),
    }))
}
function draftFor(id: string) { return drafts.value.find(item => item.id === id) }
function fieldsFor(draft: AssistantDraft) { return fieldState[draft.id] || [] }
function fieldError(field: Field) {
  if (field.kind === 'tasks') {
    if (!field.tasks.length) return '请至少添加一项任务'
    const missing = field.tasks.findIndex(item => !item.title.trim())
    if (missing >= 0) return '请填写第 ' + (missing + 1) + ' 项任务标题'
  }
  if (field.kind === 'list') {
    const questions = field.value.split('\n').map(line => line.trim()).filter(Boolean)
    if (!questions.length || questions.length > 5) return '请填写 1 至 5 道练习题，每行一道'
    if (questions.some(item => item.length > 2000)) return '每道练习题最多 2000 字'
  }
  if (field.key === 'question_count' && (!Number.isInteger(field.numberValue) || field.numberValue < 1 || field.numberValue > 5)) return '请填写 1 至 5 的整数'
  if (['title', 'name', 'content'].includes(field.key)) {
    const max = field.key === 'content' ? 200000 : 200
    if (!field.value.trim()) return '请填写' + fieldLabel(field.key)
    if (field.value.trim().length > max) return fieldLabel(field.key) + '最多 ' + max + ' 字'
  }
  return ''
}
function hasErrors(draft: AssistantDraft) { return fieldsFor(draft).some(fieldError) }
function editable(draft: AssistantDraft) { return draft.status === 'draft' || draft.status === 'failed' }
function payloadFrom(draft: AssistantDraft) {
  const payload = { ...draft.payload }
  for (const field of fieldState[draft.id] || []) payload[field.key] = field.kind === 'number' ? field.numberValue : field.kind === 'boolean' ? field.booleanValue
    : field.kind === 'tasks' ? field.tasks.map(task => ({
      ...task.original, title: task.title.trim(), due_at: task.dueAt || null,
    }))
      : field.kind === 'list' ? field.value.split('\n').map(item => item.trim()).filter(Boolean) : ['starts_on', 'ends_on'].includes(field.key) && !field.value.trim() ? null : field.value
  return payload
}
async function load() {
  loading.value = true; error.value = false
  try {
    const { data } = await assistantApi.drafts(props.workflow.workflow_id)
    drafts.value = data.items || []
    drafts.value.forEach(rebuildFields)
  } catch { error.value = true }
  finally { loading.value = false }
}
function replaceDraft(updated: AssistantDraft) {
  const index = drafts.value.findIndex(item => item.id === updated.id)
  if (index >= 0) drafts.value.splice(index, 1, updated)
  rebuildFields(updated)
}
async function save(draft: AssistantDraft) {
  if (busyId.value || hasErrors(draft)) return
  busyId.value = draft.id
  try { replaceDraft((await assistantApi.updateDraft(draft.id, draft.revision, payloadFrom(draft))).data); ElMessage.success('草稿修改已保存') }
  catch { ElMessage.error('草稿修改未保存，请刷新后重试') }
  finally { busyId.value = '' }
}
async function confirm(draft: AssistantDraft) {
  if (busyId.value || hasErrors(draft)) return
  busyId.value = draft.id
  try {
    const updated = (await assistantApi.confirmDraft(draft.id, draft.revision, payloadFrom(draft))).data
    replaceDraft(updated)
    if (updated.status === 'failed') ElMessage.error(resultMessage(updated.result) || '执行失败，可修订后重试')
    else ElMessage.success('任务执行状态已更新')
  }
  catch { ElMessage.error('执行未能确认，请检查状态后重试') }
  finally { busyId.value = '' }
}
async function cancel(draft: AssistantDraft) {
  busyId.value = draft.id
  try { replaceDraft((await assistantApi.cancelDraft(draft.id, draft.revision)).data); ElMessage.success('此步骤已取消') }
  catch { ElMessage.error('取消失败，请刷新状态后重试') }
  finally { busyId.value = '' }
}
function actionLabel(type: string) { return ({ study_plan: '学习计划', practice: '练习', retest: '薄弱点复测', resume_version: '简历新版本' } as Record<string, string>)[type] || '任务' }
function statusLabel(status?: string) { return ({ draft: '待确认', failed: '失败，可修订或重试', confirmed: '已执行', cancelled: '已取消' } as Record<string, string>)[status || ''] || '状态未知' }
function fieldLabel(key: string) { return ({ title: '标题', name: '名称', content: '内容', description: '说明', starts_on: '开始日期', ends_on: '结束日期', questions: '练习题', tasks: '计划任务', days: '天数', duration_days: '计划天数', knowledge_tag: '薄弱知识点', weak_points: '薄弱点', source: '来源', notes: '备注' } as Record<string, string>)[key] || key.replace(/_/g, ' ') }
function readable(value: unknown): string { if (typeof value === 'string') return value; if (value == null) return '—'; if (typeof value === 'object') return JSON.stringify(value); return String(value) }
function resultMessage(value: unknown) { return value && typeof value === 'object' && 'message' in value ? String(value.message) : readable(value) }
function resultUrl(value: unknown) { return value && typeof value === 'object' && 'url' in value && typeof value.url === 'string' ? value.url : '' }
function resultQuestions(value: unknown): string[] {
  return value && typeof value === 'object' && 'questions' in value && Array.isArray(value.questions) ? value.questions.map(String) : []
}
function dependencyLabel(draft?: AssistantDraft) {
  if (!draft?.depends_on) return ''
  const step = props.workflow.steps.find(item => item.id === draft.depends_on)
  return step ? `第 ${step.step} 步` : '前置步骤已关联'
}
function visiblePayload(draft: AssistantDraft) {
  const safeKeys = new Set(['title', 'name', 'content', 'starts_on', 'ends_on', 'questions', 'tasks', 'notes'])
  return Object.entries(draft.payload || {}).filter(([key]) => safeKeys.has(key)).map(([key, value]) => ({ key, value }))
}
function sourceText(value: unknown) {
  if (!value || typeof value !== 'object') return ''
  if ('basis' in value && typeof value.basis === 'string') return value.basis
  if ('knowledge_tag' in value && typeof value.knowledge_tag === 'string') return '已发布答卷的知识点「' + value.knowledge_tag + '」'
  if ('suggestions' in value && Array.isArray(value.suggestions)) return value.suggestions.map(String).join('、')
  return ''
}
watch(() => props.workflow.workflow_id, () => { void load() })
onMounted(load)
</script>

<style scoped>
.workflow-card { margin: 14px 0; padding: 14px; border: 1px solid #d8e3fa; border-radius: 12px; background: var(--edu-surface, #fff); }
header, .step-heading, .draft-actions, .workflow-links { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
header { justify-content: space-between; border-bottom: 1px solid var(--edu-border); padding-bottom: 8px; }
header div { display: flex; flex-direction: column; gap: 3px; } header span, .muted { color: var(--edu-muted); font-size: 12px; overflow-wrap: anywhere; }
.workflow-steps { padding-left: 22px; } .workflow-steps li { margin: 12px 0; padding-left: 3px; }
.step-heading { justify-content: space-between; } .step-heading span { color: #345cde; font-size: 12px; }
.payload-form :deep(.el-form-item__error) { position: static; line-height: 1.5; }
.payload-form { margin-top: 8px; } .payload-form :deep(.el-form-item) { margin-bottom: 10px; }
.plan-edit { display: grid; gap: 6px; width: 100%; }
.plan-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(125px, auto) auto; gap: 6px; }
.plan-row input { width: 100%; min-height: 44px; min-width: 0; box-sizing: border-box; border: 1px solid var(--edu-border); border-radius: 6px; padding: 5px 8px; font: inherit; color: inherit; background: var(--edu-surface); }
.payload-readonly { display: grid; grid-template-columns: minmax(80px, 130px) 1fr; gap: 5px 10px; font-size: 13px; } dt { color: var(--edu-muted); } dd { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.draft-actions { margin-top: 8px; } .workflow-links { border-top: 1px solid var(--edu-border); padding-top: 10px; } .workflow-links a { color: var(--edu-accent); }
.result { padding: 8px; border-radius: 6px; background: #f0f7f4; white-space: pre-wrap; overflow-wrap: anywhere; } .error { color: #b42318; }
@media (max-width: 520px) {
  .workflow-card { padding: 10px; }
  .payload-readonly { grid-template-columns: 1fr; }
  .plan-row { grid-template-columns: minmax(0, 1fr) auto; }
  .plan-row input:first-child { grid-column: 1 / -1; }
}
</style>
