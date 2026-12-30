<template>
  <div class="career-page interview-setup">
    <header class="page-intro">
      <span class="intro-icon intro-interview" aria-hidden="true"><img src="@/assets/tool-interview.svg" alt="" /></span>
      <div>
        <h1>模拟面试</h1>
        <p>选择目标岗位，开启有针对性的面试练习。</p>
      </div>
    </header>

    <div class="career-grid">
      <section class="career-card setup-card" aria-labelledby="interview-setup-heading">
        <h2 id="interview-setup-heading">开始模拟面试</h2>
        <p v-if="resumeNotice" role="alert" class="form-notice">{{ resumeNotice }}</p>
        <p v-if="resumeListError" role="alert" class="form-notice">
          简历列表加载失败。
          <el-button text :loading="resumeListLoading" @click="fetchResumes">重试</el-button>
        </p>
        <el-button v-if="sourceRetry" text :loading="resolvingResume" @click="resolveSource">重试来源简历</el-button>

        <div v-if="continueSession" class="continue-session">
          <div><strong>继续上次面试</strong><p>{{ continueSession.target_position || '未填写岗位' }}</p></div>
          <el-button @click="openHistory(continueSession)">继续面试</el-button>
        </div>
        <el-form :model="form" label-position="top">
          <el-form-item label="目标岗位" required :error="positionError">
            <el-input
              ref="positionInput"
              v-model="form.targetPosition"
              maxlength="128" show-word-limit
              placeholder="例如：Java 后端开发工程师"
              :disabled="loading"
              :aria-invalid="Boolean(positionError)"
              aria-describedby="position-help"
              @blur="onPositionBlur"
              @input="onPositionInput"
              @keyup.enter="startInterview"
            />
            <p id="position-help" class="field-help">填写岗位，或选择下方常用岗位。</p>
            <div class="position-options" role="group" aria-label="常用岗位">
              <el-button v-for="position in positions" :key="position" :disabled="loading"
                :aria-pressed="form.targetPosition === position" @click="choosePosition(position)">{{ position }}</el-button>
              <el-button v-if="profileStore.targetPosition && form.targetPosition !== profileStore.targetPosition"
                :disabled="loading" @click="choosePosition(profileStore.targetPosition.slice(0, 128))">
                填入意向岗位（{{ profileStore.targetPosition }}）
              </el-button>
            </div>
          </el-form-item>
          <el-form-item label="关联简历（可选）" for="interview-resume">
            <select
              id="interview-resume"
              class="association-select"
              v-model="form.resumeReviewId"
              aria-describedby="interview-resume-help"
              @change="selectResumeReview(form.resumeReviewId)"
              :disabled="loading || resolvingResume"
            >
              <option value="">不关联简历</option>
              <option
                v-for="r in resumeHistory"
                :key="r.review_id"
                :value="r.review_id"
              >{{ resumeOptionLabel(r) }}</option>
            </select>
            <p id="interview-resume-help" class="field-help">选择已完成的简历审查报告，为面试提供背景。</p>
          </el-form-item>
          <el-form-item label="简历版本（可选）" for="interview-resume-version">
            <select id="interview-resume-version" v-model="form.resumeVersionId" class="association-select"
              aria-describedby="interview-version-help" :disabled="loading || resolvingResume" @change="selectResumeVersion(form.resumeVersionId)">
              <option value="">{{ form.resumeReviewId ? '使用所选报告' : '不关联简历版本' }}</option>
              <option v-for="version in reviewedVersions" :key="version.id" :value="version.id">{{ versionLabel(version) }}</option>
            </select>
            <p id="interview-version-help" class="field-help">选择版本后会自动关联该版本最近一次成功审查。</p>
          </el-form-item>
          <el-form-item>
            <el-button
              type="primary"
              :loading="loading"
              :disabled="startDisabled"
              :aria-describedby="startDisabledReason ? 'start-reason' : undefined"
              class="primary-action"
              @click="startInterview"
            >
              开始面试
            </el-button>
            <p v-if="startDisabledReason" id="start-reason" class="start-reason" role="status">{{ startDisabledReason }}</p>
          </el-form-item>
        </el-form>
        <details class="flow-preview" open>
          <summary>面试流程</summary>
          <ol><li>热身</li><li>技术基础</li><li>项目深挖</li><li>总结</li></ol>
        </details>
      </section>

      <section class="career-card history-card" aria-labelledby="interview-history-heading">
        <div class="panel-heading">
          <div>
            <h2 id="interview-history-heading">历史面试记录</h2>
            <p class="panel-sub">按时间倒序展示最近的模拟面试</p>
          </div>
          <el-button :icon="Refresh" circle size="small" :loading="historyLoading" aria-label="刷新面试记录" title="刷新面试记录" @click="fetchHistory" />
        </div>

        <div v-if="historyError" class="load-error" role="alert">
          面试记录加载失败，请刷新重试。
          <el-button text type="primary" :loading="historyLoading" @click="fetchHistory">重试</el-button>
        </div>
        <p v-else-if="historyLoading && !history.length" role="status" class="status-text">正在加载面试记录…</p>
        <template v-else-if="!history.length">
          <el-empty description="暂无模拟面试记录" :image-size="72" />
          <p class="empty-note">填写目标岗位并开始面试后，记录会显示在这里。</p>
        </template>
        <template v-else>
          <el-table class="interview-history-table" :data="history">
            <el-table-column prop="target_position" label="目标岗位" min-width="116" show-overflow-tooltip />
            <el-table-column label="综合评分" width="92">
              <template #default="{ row }">
                <span v-if="validScore(row.overall_score)" class="score-text">{{ row.overall_score }} 分</span>
                <span v-else>暂无评分</span>
              </template>
            </el-table-column>
            <!-- @vue-generic {SessionListItem} -->
            <el-table-column label="状态" width="108">
              <template #default="{ row }">
                <el-tag :type="row.status === 'finished' ? 'success' : needsRestart(row) ? 'info' : 'warning'" size="small">
                  {{ row.status === 'finished' ? '已完成' : needsRestart(row) ? '需重新开始' : '进行中' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="时间" width="136">
              <template #default="{ row }">
                <time :datetime="row.created_at || undefined" :title="formatDateTime(row.created_at)">{{ formatCompactDateTime(row.created_at) }}</time>
              </template>
            </el-table-column>
            <!-- @vue-generic {SessionListItem} -->
            <el-table-column label="操作" width="96">
              <template #default="{ row }">
                <el-button
                  text type="primary"
                  style="padding: 8px 4px; white-space: nowrap"
                  @click="openHistory(row)"
                >
                  {{ row.status === 'finished' ? '查看报告' : needsRestart(row) ? '重新开始' : '继续' }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <div class="interview-history-mobile">
            <article v-for="row in history" :key="row.session_id">
              <div class="mobile-head">
                <strong>{{ row.target_position || '未填写岗位' }}</strong>
                <el-tag :type="row.status === 'finished' ? 'success' : needsRestart(row) ? 'info' : 'warning'" size="small">
                  {{ row.status === 'finished' ? '已完成' : needsRestart(row) ? '需重新开始' : '进行中' }}
                </el-tag>
              </div>
              <p><time :datetime="row.created_at || undefined">{{ formatDateTime(row.created_at) }}</time></p>
              <p class="mobile-score">综合评分：{{ validScore(row.overall_score) ? row.overall_score + ' 分' : '暂无评分' }}</p>
              <div class="mobile-actions">
                <el-button text type="primary" @click="openHistory(row)">
                  {{ row.status === 'finished' ? '查看报告' : needsRestart(row) ? '重新开始' : '继续' }}
                </el-button>
              </div>
            </article>
          </div>
          <p v-if="historyLoading" role="status" class="status-text">正在刷新面试记录…</p>
        </template>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted, computed, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElTable, ElTableColumn } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import { Refresh } from '@element-plus/icons-vue'
import { isAxiosError } from 'axios'
import { interviewApi, type SessionListItem } from '@/student/api/interview'
import { resumeApi, type ReviewListItem, type ResumeVersion } from '@/student/api/resume'
import { useAuthStore } from '@/stores/auth'
import { useStudentProfileStore } from '@/stores/studentProfile'
import { formatCompactDateTime, formatDateTime, shortId } from '@/utils/format'
import { interviewNeedsRestart } from '@/student/utils/interviewSession'

function resumeOptionLabel(item: ReviewListItem) {
  const time = item.created_at === '来源报告' ? '来自当前简历报告' : formatDateTime(item.created_at)
  const score = validScore(item.weighted_score) ? `${item.weighted_score.toFixed(1)} 分` : '暂无评分'
  return `${time} · ${score} · #${shortId(item.review_id)}`
}

const router = useRouter()
const route = useRoute()
const loading = ref(false)
const resolvingResume = ref(typeof route.query.review_id === 'string' && !!route.query.review_id)
const historyError = ref(false)
const historyLoading = ref(false)
const resumeNotice = ref('')
const resumeListError = ref(false)
const resumeListLoading = ref(false)
const sourceRetry = ref(false)
const positionError = ref('')
const attempted = ref(false)
const positionInput = ref<{ focus: () => void } | null>(null)
const auth = useAuthStore()
const profileStore = useStudentProfileStore()
const positions = ['Java 后端开发', '前端开发', '软件测试', '数据分析']
const form = reactive({ targetPosition: '', resumeReviewId: '', resumeVersionId: '' })
function validScore(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100
}
watch(() => route.query.position, value => {
  if (typeof value === 'string') form.targetPosition = value.trim().slice(0, 128)
}, { immediate: true })
const history = ref<SessionListItem[]>([])
const resumeHistory = ref<ReviewListItem[]>([])
const resumeVersions = ref<ResumeVersion[]>([])
const reviewedVersions = computed(() => resumeVersions.value.filter(version => version.latest_review?.status === 'done' && version.latest_review_id))
function versionLabel(version: ResumeVersion) {
  const score = version.latest_review?.weighted_score
  return `V${version.version_no} · ${version.name} · ${typeof score === 'number' ? `${score.toFixed(1)} 分` : '已审查'}`
}
function selectResumeVersion(versionId: string | undefined) {
  const version = reviewedVersions.value.find(item => item.id === versionId)
  form.resumeReviewId = version?.latest_review_id || ''
  resumeNotice.value = ''
}
function selectResumeReview(reviewId: string | undefined) {
  resumeNotice.value = ''
  sourceRetry.value = false
  const linked = resumeVersions.value.find(item => item.latest_review_id === reviewId)
  form.resumeVersionId = linked?.id || ''
}

const continueSession = computed(() => history.value.find(row => row.status === 'in_progress' && !needsRestart(row)))
function needsRestart(row: SessionListItem) {
  return interviewNeedsRestart(row, auth.user?.userId)
}
function openHistory(row: SessionListItem) {
  if (needsRestart(row)) {
    form.targetPosition = (row.target_position || '').trim().slice(0, 128)
    onPositionInput()
    void router.push({ path: '/interview', query: { position: row.target_position || '' } }).then(async () => {
      await nextTick()
      positionInput.value?.focus()
    })
  } else void router.push(`/interview/${row.session_id}`)
}
function choosePosition(position: string) {
  form.targetPosition = position
  onPositionInput()
}
const startDisabled = computed(() => loading.value || resolvingResume.value || !form.targetPosition.trim())
const startDisabledReason = computed(() => {
  if (loading.value) return '正在创建面试，请稍候…'
  if (resolvingResume.value) return '正在确认来源简历是否可用，确认完成后即可开始。'
  return !form.targetPosition.trim() ? '请先填写目标岗位。' : ''
})

function validatePosition() {
  if (!form.targetPosition.trim()) return '请填写目标岗位。'
  return ''
}

function onPositionInput() {
  resumeNotice.value = ''
  if (!attempted.value) {
    if (positionError.value && form.targetPosition.trim()) positionError.value = ''
    return
  }
  positionError.value = validatePosition()
}

function onPositionBlur() {
  if (attempted.value) positionError.value = validatePosition()
}

async function startInterview() {
  if (loading.value || resolvingResume.value) return
  attempted.value = true
  positionError.value = validatePosition()
  if (positionError.value) {
    await nextTick()
    positionInput.value?.focus()
    return
  }
  loading.value = true
  try {
    if (form.resumeReviewId) {
      try {
        const { data: selected } = await resumeApi.getReview(form.resumeReviewId)
        if (selected.status !== 'done') {
          form.resumeReviewId = ''
          form.resumeVersionId = ''
          resumeNotice.value = '所选简历尚不可用于面试，已取消关联，请重新选择。'
          return
        }
      } catch (error) {
        if (isAxiosError(error) && (error.response?.status === 403 || error.response?.status === 404)) {
          resumeHistory.value = resumeHistory.value.filter(item => item.review_id !== form.resumeReviewId)
          form.resumeReviewId = ''
          form.resumeVersionId = ''
          resumeNotice.value = '所选简历已删除或无权访问，已取消关联，请重新选择。'
        } else {
          resumeNotice.value = '无法确认所选简历是否可用，请检查网络后重试；已保留当前选择。'
        }
        return
      }
    }
    const { data } = await interviewApi.startSession({
      target_position: form.targetPosition.trim(),
      resume_review_id: form.resumeReviewId || null,
      resume_version_id: form.resumeVersionId || null,
    })
    router.push(`/interview/${data.session_id}`)
  } catch { ElMessage.error('创建面试失败，请检查岗位和所选简历后重试。') } finally {
    loading.value = false
  }
}

async function fetchHistory() {
  if (historyLoading.value) return
  historyLoading.value = true
  historyError.value = false
  try {
    const { data } = await interviewApi.listSessions()
    history.value = data.items
  } catch { historyError.value = true } finally { historyLoading.value = false }
}

async function fetchResumes() {
  if (resumeListLoading.value) return
  resumeListLoading.value = true
  try {
    const { data } = await resumeApi.listReviews()
    const selected = resumeHistory.value.find(r => r.review_id === form.resumeReviewId)
    const items = data.items.filter(r => r.status === 'done')
    if (selected && !items.some(r => r.review_id === selected.review_id)) items.unshift(selected)
    resumeHistory.value = items
    try { resumeVersions.value = (await resumeApi.listVersions()).data.items } catch { /* optional version list */ }
    resumeListError.value = false
  } catch { resumeListError.value = true } finally { resumeListLoading.value = false }
}

async function resolveSource() {
  const source = typeof route.query.review_id === 'string' ? route.query.review_id : ''
  if (!source) return
  resolvingResume.value = true
  sourceRetry.value = false
  try {
    const { data } = await resumeApi.getReview(source)
    if (data.status !== 'done') { resumeNotice.value = '来源简历尚不可用于面试，请选择其他已完成的简历。'; return }
    if (!resumeHistory.value.some(item => item.review_id === source)) {
      resumeHistory.value.unshift({ review_id: source, status: 'done', created_at: '来源报告', weighted_score: data.weighted_score })
    }
    form.resumeReviewId = source
    const linkedVersion = resumeVersions.value.find(
      item => item.id === data.version_id || item.latest_review_id === source,
    )
    form.resumeVersionId = linkedVersion?.id || ''
    resumeNotice.value = ''
  } catch (error) {
    const unavailable = isAxiosError(error) && (error.response?.status === 403 || error.response?.status === 404)
    sourceRetry.value = !unavailable
    resumeNotice.value = unavailable
      ? '来源简历已删除或无权访问，请重新选择；未自动关联其他简历。'
      : '无法确认来源简历，请检查网络后重试；未自动关联其他简历。'
  }
  finally { resolvingResume.value = false }
}

onMounted(async () => {
  void fetchHistory()
  await Promise.all([fetchResumes(), profileStore.ensureLoaded()])
  if (!form.targetPosition && !route.query.position && profileStore.prefillTargetPosition) {
    form.targetPosition = profileStore.prefillTargetPosition.slice(0, 128)
  }
  await resolveSource()
})
</script>

<style scoped>
.career-page { max-width: 1200px; margin: 0 auto; }
.page-intro { margin: 3px 0 24px; }
.intro-icon { flex: none; display: grid; place-items: center; width: 72px; height: 72px; border-radius: 18px; }
.intro-icon img { width: 60px; height: 60px; object-fit: contain; }
.intro-interview { background: #f2eeff; }
.career-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; align-items: start; }
@media (min-width: 1280px) {
  .career-grid { grid-template-columns: minmax(0, 340px) minmax(0, 1fr); }
}
.career-card { min-width: 0; padding: clamp(18px, 2vw, 24px); border: 1px solid var(--edu-border); border-radius: 20px; background: var(--edu-surface); box-shadow: 0 8px 24px #345cde0a; }
.career-card h2 { margin: 0 0 18px; font-size: 18px; }
.setup-card { border-color: #e2dcf7; background: linear-gradient(135deg, #f5f1ff, #fff 58%); }
.panel-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 14px; }
.panel-heading h2 { margin: 0; }
.panel-sub { margin: 4px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.5; }
.form-notice { margin: 0 0 12px; padding: 8px 10px; border-radius: 8px; background: #fff7e5; color: #7a4b00; font-size: 13px; line-height: 1.65; }
.field-help { margin: 4px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.55; width: 100%; }
.continue-session { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 16px; padding: 12px; background: #edf2ff; border-radius: 12px; overflow-wrap: anywhere; }
.continue-session p { margin: 3px 0 0; color: #526580; }
.continue-session .el-button, .position-options .el-button, .load-error .el-button, .flow-preview summary { min-height: 44px; }
.panel-heading .el-button.is-circle { width: 40px; height: 40px; min-width: 40px; min-height: 40px; padding: 0; flex: none; aspect-ratio: 1; }
.position-options { display: flex; flex-wrap: wrap; gap: 6px; width: 100%; margin-top: 8px; }
.position-options .el-button { margin-left: 0; }
.position-options .el-button[aria-pressed="true"] { border-color: #345cde; background: #edf2ff; color: #294dbe; }
.flow-preview summary { align-content: center; cursor: pointer; color: #294dbe; }
.flow-preview ol { display: flex; flex-wrap: wrap; gap: 4px 28px; padding-left: 22px; margin: 0; color: #526580; }
.start-reason { margin: 8px 0 0; width: 100%; color: var(--edu-muted); font-size: 13px; line-height: 1.55; }
.primary-action { min-height: 44px; min-width: 128px; }
.interview-setup :deep(.el-input__wrapper) { min-height: 44px; }
.association-select { width: 100%; min-width: 0; min-height: 44px; padding: 0 10px; border: 1px solid var(--edu-border); border-radius: 8px; color: var(--edu-ink); background: var(--edu-surface); font: inherit; text-overflow: ellipsis; }
.association-select:focus-visible { outline: 2px solid var(--edu-accent); outline-offset: 2px; }
.score-text { color: var(--edu-ink); font-weight: 650; }
.load-error { margin: 4px 0 12px; color: var(--edu-danger); font-size: 14px; line-height: 1.7; }
.status-text { margin: 12px 0; color: var(--edu-muted); font-size: 14px; }
.empty-note { margin: 8px 0 0; padding: 10px 12px; border-radius: 10px; background: var(--edu-soft); color: var(--edu-muted); font-size: 13px; line-height: 1.65; }
.interview-setup :deep(.el-empty) { padding: 18px 0 8px; }
.interview-history-mobile { display: none; }
.interview-history-mobile article { display: grid; gap: 6px; padding: 16px 0; border-bottom: 1px solid var(--edu-border); overflow-wrap: anywhere; }
.mobile-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.mobile-head strong { font-size: 15px; color: var(--edu-ink); min-width: 0; overflow-wrap: anywhere; }
.interview-history-mobile p { margin: 0; color: var(--edu-muted); font-size: 14px; }
.interview-history-mobile .mobile-score { color: var(--edu-ink); font-size: 15px; font-weight: 650; }
.mobile-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }
.mobile-actions .el-button { min-height: 44px; margin-left: 0; }
@media (max-width: 940px) {
  .page-intro h1 { font-size: 24px; }
  .page-intro p { font-size: 13px; }
  .intro-icon { width: 54px; height: 54px; border-radius: 14px; }
  .intro-icon img { width: 48px; height: 48px; }
  .interview-setup :deep(.el-form-item) { display: block; }
  .interview-setup :deep(.el-form-item__label) { width: auto !important; justify-content: flex-start; }
  .interview-setup :deep(.el-form-item__content) { margin-left: 0 !important; }
  .interview-history-table { display: none; }
  .interview-history-mobile { display: block; }
}
</style>
