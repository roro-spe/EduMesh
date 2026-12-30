<template>
  <section class="profile-page" aria-labelledby="profile-title">
    <header class="profile-intro">
      <h1 id="profile-title">个人中心</h1>
      <p><el-icon aria-hidden="true"><Lock /></el-icon>全部选填，仅本人可见，默认不会发送给 AI；如需带入意向岗位可在下方开启。</p>
    </header>

    <div v-if="state === 'loading'" class="profile-card profile-state" role="status">
      <el-icon class="is-loading" aria-hidden="true"><Loading /></el-icon>
      正在读取资料…
    </div>
    <div v-else-if="state !== 'ready'" class="profile-card profile-state">
      <p role="alert">{{ accessMessages[state] }}</p>
      <el-button v-if="state === 'error'" type="primary" @click="loadProfile">重试</el-button>
      <el-button v-else-if="state === 'session-changed'" type="primary" @click="reloadPage">重新加载</el-button>
      <el-button v-else type="primary" @click="router.push({ name: 'dashboard' })">返回工作台</el-button>
    </div>

    <template v-else>
      <div class="profile-card identity-card">
        <span class="profile-avatar" aria-hidden="true">{{ avatarInitial }}</span>
        <div class="identity-text">
          <h2>{{ displayName }}</h2>
          <p>{{ saved.nickname ? `登录账号 ${accountName}` : '学生账号' }}</p>
        </div>
        <p v-if="isEmpty" class="empty-note">可从任意一项开始填写</p>
      </div>

      <form ref="profileForm" class="profile-form" autocomplete="off" novalidate @submit.prevent="saveProfile">
        <fieldset v-for="section in sections" :key="section.title" class="profile-card" :disabled="saving">
          <legend class="visually-hidden">{{ section.title }}</legend>
          <h2 class="section-title" aria-hidden="true"><el-icon><component :is="section.icon" /></el-icon>{{ section.title }}</h2>
          <div class="profile-fields">
            <div v-for="field in section.fields" :key="field.key" class="profile-field" :class="{ 'field-full': field.kind === 'textarea' }">
              <div class="field-label-row">
                <label :for="`profile-${field.key}`">{{ field.label }}</label>
                <small v-if="field.limit" class="char-count">{{ Array.from(draft[field.key]).length }} / {{ field.limit }}</small>
              </div>
              <select v-if="field.kind === 'select'" :id="`profile-${field.key}`" v-model="draft[field.key]"
                :aria-invalid="Boolean(errors[field.key])" :aria-describedby="descriptionId(field)" @change="clearFeedback(field.key)">
                <option value="">未选择</option>
                <option v-for="option in educationOptions" :key="option" :value="option">{{ option }}</option>
              </select>
              <textarea v-else-if="field.kind === 'textarea'" :id="`profile-${field.key}`" v-model="draft[field.key]" rows="3"
                :placeholder="field.placeholder"
                :aria-invalid="Boolean(errors[field.key])" :aria-describedby="descriptionId(field)"
                @input="clearFeedback(field.key)" @blur="validateField(field.key)" />
              <template v-else>
                <input :id="`profile-${field.key}`" v-model="draft[field.key]" type="text"
                  :placeholder="field.placeholder"
                  :list="field.datalistOptions ? `profile-${field.key}-list` : undefined"
                  :inputmode="field.kind === 'year' ? 'numeric' : undefined"
                  :aria-invalid="Boolean(errors[field.key])" :aria-describedby="descriptionId(field)"
                  @input="clearFeedback(field.key)" @blur="validateField(field.key)" />
                <datalist v-if="field.datalistOptions" :id="`profile-${field.key}-list`">
                  <option v-for="option in field.datalistOptions" :key="option" :value="option" />
                </datalist>
              </template>
              <div v-if="field.quickOptions?.length" class="quick-picks" role="group" :aria-label="`${field.label}快捷选项`">
                <button v-for="option in field.quickOptions" :key="option" type="button"
                  class="quick-pick-chip" :class="{ 'is-selected': isOptionSelected(field, option) }"
                  :aria-pressed="isOptionSelected(field, option)" @click="toggleQuickOption(field, option)">
                  <el-icon v-if="isOptionSelected(field, option)" class="pick-check"><Check /></el-icon>
                  <span>{{ option }}</span>
                </button>
              </div>
              <p v-if="field.hint" :id="`profile-${field.key}-hint`" class="field-hint">{{ field.hint }}</p>
              <p v-if="errors[field.key]" :id="`profile-${field.key}-error`" class="field-error">{{ errors[field.key] }}</p>
            </div>
          </div>
        </fieldset>

        <footer class="profile-card profile-actions">
          <div class="profile-feedback">
            <p v-if="saveError" class="field-error" role="alert">{{ saveError }}</p>
            <p v-else class="status-text" role="status" :class="{ 'status-saved': didSave && !hasChanges }">
              {{ didSave && !hasChanges ? '已保存' : hasChanges ? '有未保存的修改' : '暂无修改' }}
            </p>
          </div>
          <el-button type="primary" native-type="submit" :disabled="!hasChanges || saving" :loading="saving">
            {{ saving ? '正在保存' : '保存修改' }}
          </el-button>
        </footer>
      </form>

      <section class="profile-card privacy-pref-card" aria-labelledby="pref-heading">
        <div class="pref-copy">
          <h2 id="pref-heading">求职联动偏好（仅本机）</h2>
          <p>开启后，模拟面试设置页与简历上传页会自动读取上方「意向岗位」作为参考或预填；关闭后保持完全隔离。</p>
        </div>
        <label class="pref-toggle">
          <input type="checkbox" :checked="profileStore.allowCareerPrefill"
            @change="profileStore.setAllowCareerPrefill(($event.target as HTMLInputElement).checked)" />
          <span>允许带入意向岗位</span>
        </label>
      </section>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { isAxiosError } from 'axios'
import { Aim, Check, Loading, Lock, School } from '@element-plus/icons-vue'
import { onBeforeRouteLeave, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useStudentProfileStore } from '@/stores/studentProfile'
import { friendlyName } from '@/utils/format'
import { studentProfileApi, type StudentProfile } from '@/student/api/profile'

type ProfileKey = keyof StudentProfile
type FormValues = Record<ProfileKey, string>
interface Field {
  key: ProfileKey
  label: string
  kind?: 'textarea' | 'year' | 'select'
  limit?: number
  hint?: string
  placeholder?: string
  quickOptions?: string[]
  datalistOptions?: string[]
  pickMode?: 'single' | 'multi-tag' | 'multi-goal'
}

const sections = [
  { title: '基本资料与教育经历', icon: School, fields: [
    { key: 'nickname', label: '昵称', limit: 30 },
    { key: 'school', label: '学校', limit: 100 },
    { key: 'education', label: '学历', kind: 'select' },
    { key: 'major', label: '专业', limit: 100 },
    {
      key: 'enrollment_year',
      label: '入学年份',
      kind: 'year',
      placeholder: '选择或输入入学年份，如 2023',
      quickOptions: ['2021', '2022', '2023', '2024', '2025', '2026'],
      datalistOptions: ['2026', '2025', '2024', '2023', '2022', '2021', '2020', '2019', '2018', '2017', '2016'],
      pickMode: 'single',
    },
    {
      key: 'graduation_year',
      label: '毕业届别',
      kind: 'year',
      hint: '预计或实际毕业年',
      placeholder: '选择或输入毕业年份，如 2027',
      quickOptions: ['2025', '2026', '2027', '2028', '2029', '2030'],
      datalistOptions: ['2032', '2031', '2030', '2029', '2028', '2027', '2026', '2025', '2024', '2023', '2022'],
      pickMode: 'single',
    },
  ] as Field[] },
  { title: '学习与发展', icon: Aim, fields: [
    {
      key: 'interests',
      label: '兴趣方向',
      limit: 200,
      placeholder: '可手动输入，或点击下方常用方向多选',
      quickOptions: ['后端开发', '前端开发', '人工智能 / LLM', '数据分析', '算法与数据结构', '云计算与运维', '软件测试', '产品与交互'],
      pickMode: 'multi-tag',
    },
    {
      key: 'target_position',
      label: '意向岗位',
      limit: 100,
      placeholder: '可手动输入，或点击下方常见岗位选择',
      quickOptions: ['Java 后端开发', '前端开发', 'AI 应用工程师', '算法工程师', '数据分析师', '软件测试', '全栈开发', '产品经理'],
      datalistOptions: ['Java 后端开发', '前端开发', 'AI 应用工程师', '算法工程师', '数据分析师', '软件测试', '全栈开发', '产品经理', 'Python 后端开发', '运维开发工程师'],
      pickMode: 'single',
    },
    {
      key: 'learning_goals',
      label: '学习目标',
      kind: 'textarea',
      limit: 500,
      placeholder: '可自由填写阶段目标，或点击下方常用目标快速填入',
      quickOptions: ['夯实计算机基础与核心课程', '准备秋招/春招技术面试', '完成高质量简历与项目作品', '备战课程考试与阶段测验', '系统学习 AI 与大模型应用开发', '提升算法刷题与编程实战能力'],
      pickMode: 'multi-goal',
    },
  ] as Field[] },
]
const fields = sections.flatMap(section => section.fields)
const educationOptions = ['初中', '高中', '中专', '专科', '本科', '硕士', '博士', '其他']

function formValues(profile?: StudentProfile): FormValues {
  return Object.fromEntries(fields.map(({ key }) => [key, String(profile?.[key] ?? '')])) as FormValues
}

const auth = useAuthStore()
const profileStore = useStudentProfileStore()
const router = useRouter()
const accessMessages = {
  error: '暂时无法读取资料，请稍后重试。',
  forbidden: '此账号无法访问个人中心。',
  'session-changed': '登录状态已变化，请重新加载个人中心。',
}
const state = ref<'loading' | 'ready' | keyof typeof accessMessages>('loading')
const profileForm = ref<HTMLFormElement>()
const saved = ref(formValues())
const draft = ref(formValues())
const errors = ref<Partial<FormValues>>({})
const saveError = ref('')
const saving = ref(false)
const didSave = ref(false)
const accountName = computed(() => friendlyName(auth.user?.username) || '学生')
const displayName = computed(() => saved.value.nickname || accountName.value)
const avatarInitial = computed(() => Array.from(displayName.value)[0]?.toUpperCase() ?? '学')
const isEmpty = computed(() => fields.every(({ key }) => saved.value[key] === ''))
const hasChanges = computed(() => fields.some(({ key }) => draft.value[key].trim() !== saved.value[key]))
let request: AbortController | undefined

function descriptionId(field: Field) {
  const hint = field.hint ? `profile-${field.key}-hint` : ''
  const error = errors.value[field.key] ? `profile-${field.key}-error` : ''
  return [hint, error].filter(Boolean).join(' ') || undefined
}

function clearFeedback(key: ProfileKey) {
  delete errors.value[key]
  if (key === 'enrollment_year') delete errors.value.graduation_year
  saveError.value = ''
  didSave.value = false
}

function splitFieldTokens(field: Field, raw: string) {
  const separator = field.pickMode === 'multi-goal' ? /[；;\n]+/ : /[、，,；;]+/
  return raw.split(separator).map(item => item.trim()).filter(Boolean)
}

function isOptionSelected(field: Field, option: string) {
  const value = draft.value[field.key].trim()
  if (!value) return false
  if (field.pickMode === 'multi-tag' || field.pickMode === 'multi-goal') {
    return splitFieldTokens(field, value).includes(option)
  }
  return value === option
}

function toggleQuickOption(field: Field, option: string) {
  if (saving.value) return
  if (field.pickMode === 'multi-tag' || field.pickMode === 'multi-goal') {
    const tokens = splitFieldTokens(field, draft.value[field.key])
    const joiner = field.pickMode === 'multi-goal' ? '；' : '、'
    const next = tokens.includes(option)
      ? tokens.filter(item => item !== option)
      : [...tokens, option]
    const joined = next.join(joiner)
    if (field.limit && Array.from(joined).length > field.limit && !tokens.includes(option)) return
    draft.value[field.key] = joined
  } else {
    draft.value[field.key] = draft.value[field.key].trim() === option ? '' : option
  }
  clearFeedback(field.key)
  validateField(field.key)
}

function applyProfile(profile: StudentProfile) {
  saved.value = formValues(profile)
  draft.value = { ...saved.value }
  profileStore.setProfile(profile)
}

function denyAccess(status?: number) {
  state.value = 'forbidden'
  saved.value = formValues()
  draft.value = formValues()
  if (status === 401) auth.logout()
  if (!auth.token) void router.replace({ name: 'login', query: { next: 'profile' } })
}

function resetProfile() {
  request?.abort()
  saved.value = formValues()
  draft.value = formValues()
  errors.value = {}
  saveError.value = ''
  saving.value = false
  didSave.value = false
}

function reloadPage() {
  window.location.reload()
}

function sessionIsCurrent(token: string) {
  if (token === auth.token && token === localStorage.getItem('edu-agent-token')) return true
  resetProfile()
  state.value = 'session-changed'
  return false
}

function onStorageChange(event: StorageEvent) {
  if (event.storageArea === localStorage && (event.key === 'edu-agent-token' || event.key === null) && auth.token) {
    sessionIsCurrent(auth.token)
  }
}

async function loadProfile() {
  resetProfile()

  const token = auth.token
  if (!token || auth.user?.role !== 'student') {
    denyAccess()
    return
  }
  if (!sessionIsCurrent(token)) return

  state.value = 'loading'
  const controller = new AbortController()
  request = controller
  try {
    const profile = await studentProfileApi.get(token, controller.signal)
    if (controller.signal.aborted || !sessionIsCurrent(token)) return
    applyProfile(profile)
    state.value = 'ready'
  } catch (error) {
    if (controller.signal.aborted || !sessionIsCurrent(token)) return
    const status = isAxiosError(error) ? error.response?.status : undefined
    if (status === 401 || status === 403) denyAccess(status)
    else state.value = 'error'
  }
}

function validateField(key: ProfileKey) {
  const field = fields.find(item => item.key === key)
  if (!field) return
  const value = draft.value[key].trim()
  delete errors.value[key]
  if (field.limit && Array.from(value).length > field.limit) {
    errors.value[key] = `最多输入 ${field.limit} 个字符。`
  }
  if (field.kind === 'year' && value && (!/^\d{4}$/.test(value) || Number(value) < 1900 || Number(value) > 2100)) {
    errors.value[key] = '请输入 1900 至 2100 之间的年份。'
  }
  const enrollment = draft.value.enrollment_year.trim()
  const graduation = draft.value.graduation_year.trim()
  if ((key === 'enrollment_year' || key === 'graduation_year') && enrollment && graduation
      && /^\d{4}$/.test(enrollment) && /^\d{4}$/.test(graduation) && Number(enrollment) > Number(graduation)) {
    errors.value.graduation_year = '毕业届别不能早于入学年份。'
  }
}

function validate(fieldsToSave: FormValues) {
  for (const { key, kind, limit } of fields) {
    const value = fieldsToSave[key]
    if (limit && Array.from(value).length > limit) errors.value[key] = `最多输入 ${limit} 个字符。`
    if (kind === 'year' && value && (!/^\d{4}$/.test(value) || Number(value) < 1900 || Number(value) > 2100)) {
      errors.value[key] = '请输入 1900 至 2100 之间的年份。'
    }
  }
  const { enrollment_year, graduation_year } = fieldsToSave
  if (enrollment_year && graduation_year && !errors.value.enrollment_year && !errors.value.graduation_year
      && Number(enrollment_year) > Number(graduation_year)) {
    errors.value.graduation_year = '毕业届别不能早于入学年份。'
  }
}

async function focusFirstError() {
  await nextTick()
  profileForm.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
}

async function saveProfile() {
  const token = auth.token
  if (!token || auth.user?.role !== 'student' || state.value !== 'ready' || !hasChanges.value || saving.value) return
  if (!sessionIsCurrent(token)) return
  errors.value = {}
  saveError.value = ''
  const values = Object.fromEntries(fields.map(({ key }) => [key, draft.value[key].trim()])) as FormValues
  validate(values)
  if (Object.keys(errors.value).length) {
    saveError.value = '请检查标出的字段。'
    await focusFirstError()
    return
  }

  const changedFields = fields.filter(({ key }) => values[key] !== saved.value[key])
  const patch = Object.fromEntries(changedFields.map(({ key, kind }) => {
    const value = values[key]
    return [key, value ? (kind === 'year' ? Number(value) : value) : null]
  })) as Partial<StudentProfile>

  saving.value = true
  const controller = new AbortController()
  request = controller
  try {
    const profile = await studentProfileApi.update(patch, token, controller.signal)
    if (controller.signal.aborted || !sessionIsCurrent(token)) return
    applyProfile(profile)
    didSave.value = true
  } catch (error) {
    if (controller.signal.aborted || !sessionIsCurrent(token)) return
    const status = isAxiosError(error) ? error.response?.status : undefined
    if (status === 401 || status === 403) denyAccess(status)
    else if (status === 422) {
      const details = isAxiosError<{ detail?: { loc?: unknown[] }[] }>(error) ? error.response?.data?.detail : undefined
      if (Array.isArray(details)) {
        for (const { key } of fields) {
          if (details.some(item => Array.isArray(item?.loc) && item.loc.includes(key))) {
            errors.value[key] = '请检查此项填写内容。'
          }
        }
      }
      saveError.value = '资料未保存，请检查填写内容后重试。'
    } else saveError.value = '暂时无法保存，当前填写内容已保留，请重试。'
  } finally {
    if (!controller.signal.aborted) {
      saving.value = false
      if (Object.keys(errors.value).length) await focusFirstError()
    }
  }
}

function onBeforeUnload(event: BeforeUnloadEvent) {
  if (state.value === 'ready' && hasChanges.value && !saving.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}

onBeforeRouteLeave(async () => {
  if (state.value !== 'ready' || !hasChanges.value || saving.value) return true
  try {
    await ElMessageBox.confirm('当前个人资料有未保存的修改，确定要离开吗？', '未保存的修改', {
      confirmButtonText: '放弃修改并离开', cancelButtonText: '继续编辑', type: 'warning',
    })
    return true
  } catch {
    return false
  }
})

watch([() => auth.token, () => auth.user?.userId, () => auth.user?.tenantId, () => auth.user?.role], loadProfile, { immediate: true })
onMounted(() => {
  window.addEventListener('storage', onStorageChange)
  window.addEventListener('beforeunload', onBeforeUnload)
})
onBeforeUnmount(() => {
  request?.abort()
  window.removeEventListener('storage', onStorageChange)
  window.removeEventListener('beforeunload', onBeforeUnload)
})
</script>

<style scoped>
.profile-page { width: min(100%, 880px); margin-inline: auto; min-height: auto; overflow: visible; padding-bottom: 12px; }
.profile-intro { margin: 0 0 20px; }
.profile-intro h1 { margin: 0 0 8px; font-size: clamp(25px, 3vw, 32px); line-height: 1.2; }
.profile-intro p { display: flex; align-items: baseline; gap: 7px; margin: 0; color: var(--edu-muted); font-size: 14px; line-height: 1.55; }
.profile-intro .el-icon { align-self: center; flex: none; color: var(--edu-accent); }
.profile-card { box-sizing: border-box; min-width: 0; margin: 0; padding: clamp(16px, 2.5vw, 24px); border: 1px solid var(--edu-border); border-radius: 18px; background: var(--edu-surface); box-shadow: var(--edu-shadow); }
.identity-card { display: flex; gap: 14px; align-items: center; margin-bottom: 16px; }
.profile-avatar { display: grid; place-items: center; flex: none; width: 52px; height: 52px; border: 1px solid #cedcff; border-radius: 50%; background: var(--edu-soft); color: var(--edu-accent); font-size: 22px; font-weight: 700; }
.identity-text { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.identity-text h2 { margin: 0; font-size: 18px; }
.identity-text p, .empty-note, .status-text, .field-hint, .field-error { margin: 4px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.5; }
.empty-note { margin: 0; }
.profile-form { display: grid; gap: 16px; }
.section-title { display: flex; align-items: center; gap: 9px; margin: 0 0 16px; font-size: 17px; }
.section-title .el-icon { width: 30px; height: 30px; border-radius: 9px; background: var(--edu-soft); color: var(--edu-accent); }
.profile-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 13px 16px; }
.profile-field .field-label-row { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 5px; }
.profile-field label { display: block; margin: 0; font-size: 14px; font-weight: 600; }
.char-count { color: var(--edu-muted); font-size: 12px; font-weight: 400; font-variant-numeric: tabular-nums; }
.quick-picks { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.quick-pick-chip { display: inline-flex; align-items: center; gap: 4px; height: 28px; padding: 0 10px; border: 1px solid var(--edu-border); border-radius: 999px; background: #f8faff; color: var(--edu-muted); font-size: 12.5px; line-height: 1; cursor: pointer; transition: background-color var(--edu-transition), border-color var(--edu-transition), color var(--edu-transition), transform 120ms ease; }
.quick-pick-chip:hover:not(:disabled) { border-color: var(--edu-accent); color: var(--edu-accent); background: var(--edu-soft); }
.quick-pick-chip:active:not(:disabled) { transform: scale(.97); }
.quick-pick-chip.is-selected { border-color: var(--edu-accent); background: var(--edu-soft); color: var(--edu-accent); font-weight: 600; }
.pick-check { font-size: 12px; }
.profile-field input, .profile-field select, .profile-field textarea { box-sizing: border-box; display: block; width: 100%; min-height: 44px; padding: 8px 11px; border: 1px solid var(--el-border-color); border-radius: 10px; background-color: var(--edu-surface); color: var(--edu-ink); font-size: 16px; line-height: 1.45; }
.profile-field select { display: inline-block; height: 44px; padding: 0 12px; line-height: 42px; }
.profile-field textarea { resize: vertical; }
.profile-field [aria-invalid="true"] { border-color: var(--edu-danger); }
.profile-field :is(input, select, textarea):disabled { background: var(--edu-background); }
.field-full { grid-column: 1 / -1; }
.field-error { color: var(--edu-danger); }
.profile-actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding-block: 12px; }
.profile-actions p { margin: 0; }
.status-saved { color: var(--edu-success); font-weight: 650; }
.profile-actions .el-button, .profile-state .el-button { min-height: 44px; }
.profile-state { display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 12px; min-height: 110px; color: var(--edu-muted); text-align: center; }
.profile-state p { margin: 0; }
.visually-hidden { position: absolute; width: 1px; height: 1px; clip-path: inset(50%); overflow: hidden; white-space: nowrap; }
.privacy-pref-card { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-top: 16px; }
.pref-copy { min-width: 0; }
.pref-copy h2 { margin: 0 0 4px; font-size: 16px; }
.pref-copy p { margin: 0; color: var(--edu-muted); font-size: 13px; line-height: 1.5; }
.pref-toggle { display: inline-flex; align-items: center; gap: 8px; flex: none; min-height: 44px; font-size: 14px; font-weight: 600; cursor: pointer; }
.pref-toggle input { width: 18px; height: 18px; accent-color: var(--edu-accent); }
@media (max-width: 600px) {
  .privacy-pref-card { flex-direction: column; align-items: flex-start; }
  .profile-fields { grid-template-columns: 1fr; }
  .identity-card { flex-wrap: wrap; }
  .empty-note { flex: 0 0 100%; padding-top: 10px; border-top: 1px solid var(--edu-border); }
}
</style>
