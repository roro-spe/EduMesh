<template>
  <div class="career-page resume-upload">
    <header class="page-intro">
      <span class="intro-icon intro-resume" aria-hidden="true"><img src="@/assets/tool-resume.svg" alt="" /></span>
      <div>
        <h1>简历审查</h1>
        <p>上传 PDF 简历，查看六维评分与具体修改建议。</p>
      </div>
    </header>

    <div class="career-grid">
      <section class="career-card upload-card" aria-labelledby="resume-upload-heading">
        <h2 id="resume-upload-heading">上传简历</h2>
        <p v-if="profileStore.prefillTargetPosition" class="profile-target-note">
          当前意向岗位：{{ profileStore.prefillTargetPosition }}（来自个人中心）
        </p>
        <FilePicker v-model="selectedFile" v-model:error="fileError"
          extension=".pdf" :max-mib="10" label="选择 PDF 简历" :busy="loading" :progress="uploadProgress" />

        <el-button
          type="primary"
          :loading="loading"
          :disabled="!selectedFile"
          class="primary-action"
          @click="handleUpload"
        >
          {{ retryUpload ? '重试上传' : '开始审查' }}
        </el-button>
        <el-button v-if="loading" @click="uploadController?.abort()">{{ uploadProgress === 100 ? '取消等待' : '取消上传' }}</el-button>
        <p v-if="uploadNotice" class="status-text" role="status">{{ uploadNotice }}</p>
      </section>

      <section class="career-card versions-card" aria-labelledby="resume-versions-heading">
        <div class="panel-heading">
          <div><h2 id="resume-versions-heading">简历版本</h2><p class="panel-sub">修改稿确认后才会保存为新版本。</p></div>
          <el-button type="primary" size="small" @click="openVersionEditor">新建修改稿</el-button>
        </div>
        <p v-if="versionError" class="load-error" role="alert">版本加载失败，请重试。<el-button text type="primary" @click="fetchVersions">重试</el-button></p>
        <el-empty v-else-if="!versions.length" description="暂无保存的简历版本" />
        <div v-else class="version-list">
          <article v-for="version in versions" :key="version.id">
            <div class="version-info">
              <strong>V{{ version.version_no }} · {{ version.name }} <el-tag size="small" :type="versionStatusType(version.status)">{{ versionStatusLabel(version.status) }}</el-tag></strong>
              <small>{{ versionSourceLabel(version) }} · {{ formatDateTime(version.created_at) }}</small>
              <small v-if="version.interview_count !== undefined">关联面试：{{ version.interview_count }}</small>
              <small v-if="version.latest_review">最近审查：{{ version.latest_review.weighted_score == null ? '暂无评分' : `${version.latest_review.weighted_score.toFixed(1)} 分` }} · <el-button text type="primary" @click="router.push(`/resume/${version.latest_review.review_id}`)">查看报告</el-button></small>
              <small v-else-if="version.reviews?.length">最近审查：{{ versionStatusLabel(version.reviews[0].status) }}</small>
            </div>
            <div class="version-actions">
              <el-button v-if="version.parent_version_id" text type="primary" @click="openVersionComparison(version)">查看与父版本对比</el-button>
              <el-button text type="primary" :disabled="version.status === 'processing'" @click="editVersion(version)">基于此版本编辑</el-button>
              <el-button text :loading="reviewingId === version.id" :disabled="version.status === 'processing' || Boolean(reviewingId)" @click="reviewVersion(version.id)">重新审查</el-button>
            </div>
          </article>
        </div>
      </section>

      <section class="career-card history-card" aria-labelledby="resume-history-heading">
        <div class="panel-heading">
          <div>
            <h2 id="resume-history-heading">历史审查记录</h2>
            <p class="panel-sub">按时间和报告编号查找审查记录。</p>
          </div>
          <el-button :icon="Refresh" circle size="small" :loading="historyLoading" aria-label="刷新历史审查记录" title="刷新历史审查记录" @click="fetchHistory" />
        </div>

        <div v-if="historyError" class="load-error" role="alert">
          加载失败，请刷新重试。
          <el-button text type="primary" :loading="historyLoading" @click="fetchHistory">重试</el-button>
        </div>
        <p v-else-if="historyLoading && !history.length" role="status" class="status-text">正在加载记录…</p>
        <template v-else-if="!history.length">
          <el-empty description="暂无简历审查记录" :image-size="72" />
          <p class="empty-note">上传第一份 PDF 简历并开始审查后，记录会显示在这里。</p>
        </template>
        <template v-else>
          <el-table class="resume-history-table" :data="history">
            <el-table-column label="报告编号" width="110">
              <template #default="{ row }">
                <span class="record-id" :title="row.review_id">#{{ shortId(row.review_id) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="时间" width="150">
              <template #default="{ row }">
                <time :datetime="row.created_at || undefined" :title="formatDateTime(row.created_at)">{{ formatCompactDateTime(row.created_at) }}</time>
              </template>
            </el-table-column>
            <el-table-column label="综合评分" width="92">
              <template #default="{ row }">
                <span v-if="row.status === 'done' && validScore(row.weighted_score)" class="score-text">
                  {{ row.weighted_score.toFixed(1) }} 分
                </span>
                <el-tag v-else type="info" size="small">{{ row.status === 'failed' ? '审查失败' : row.status === 'processing' ? '处理中' : '暂无评分' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="操作" min-width="200">
              <!-- actions -->

              <template #default="{ row }">
                <el-button text type="primary" @click="router.push(`/resume/${row.review_id}`)">
                  {{ resumeReviewAction(row.status) }}
                </el-button>
                <el-button v-if="row.status === 'done' && row.version_id" text type="primary" @click="prepareReviewDraft(row.review_id)">生成修改稿</el-button>
                <el-button v-if="!row.version_id" text class="remove-record" @click="handleDelete(row.review_id)">
                  删除
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <div class="resume-history-mobile">
            <article v-for="row in history" :key="row.review_id">
              <strong>简历审查报告 <span class="record-id" :title="row.review_id">#{{ shortId(row.review_id) }}</span></strong>
              <p><time :datetime="row.created_at || undefined">{{ formatDateTime(row.created_at) }}</time></p>
              <p class="mobile-score">{{ row.status === 'done' && validScore(row.weighted_score) ? row.weighted_score.toFixed(1) + ' 分' : row.status === 'failed' ? '审查失败' : row.status === 'processing' ? '处理中' : '暂无评分' }}</p>
              <div class="mobile-actions">
                <el-button text type="primary" @click="router.push(`/resume/${row.review_id}`)">{{ resumeReviewAction(row.status) }}</el-button>
                <el-button v-if="row.status === 'done' && row.version_id" text type="primary" @click="prepareReviewDraft(row.review_id)">生成修改稿</el-button>
                <el-button v-if="!row.version_id" text class="remove-record" @click="handleDelete(row.review_id)">删除</el-button>
              </div>
            </article>
          </div>
          <p v-if="historyLoading" role="status" class="status-text">正在刷新记录…</p>
        </template>
      </section>
    </div>
    <el-dialog v-model="versionDialog" @opened="versionNameError ? versionNameInput?.focus() : versionContentInput?.focus()" title="保存简历修改稿" width="min(680px, 94vw)" :close-on-click-modal="false">
      <p v-if="versionForm.parentName" class="draft-source">基于 V{{ versionForm.parentVersionNo }} · {{ versionForm.parentName }} 创建新版本，原版本会保留。</p>
      <div v-if="versionForm.suggestions.length" class="draft-suggestions"><strong>审查建议</strong><ul><li v-for="(item, index) in versionForm.suggestions" :key="index">{{ item }}</li></ul></div>
      <el-form label-position="top" @submit.prevent="saveVersion">
        <el-form-item label="新版本名称" required :error="versionNameError">
          <el-input ref="versionNameInput" v-model="versionForm.name" maxlength="200" :aria-invalid="!!versionNameError" aria-required="true" />
        </el-form-item>
        <el-form-item label="简历内容" required :error="versionContentError">
          <el-input ref="versionContentInput" v-model="versionForm.content" type="textarea" :rows="12" maxlength="200000" show-word-limit :aria-invalid="!!versionContentError" aria-required="true" />
        </el-form-item>
      </el-form>
      <template #footer><el-button @click="versionDialog=false">取消</el-button><el-button type="primary" :loading="versionSaving" :disabled="!!(versionNameError || versionContentError)" @click="saveVersion">确认保存新版本</el-button></template>
    </el-dialog>
    <el-dialog v-model="comparisonDialog" :title="comparisonTitle" width="min(1000px, 96vw)">
      <p v-if="comparisonLoading" role="status">正在加载两个版本的正文…</p>
      <p v-else-if="comparisonError" class="load-error" role="alert">版本内容加载失败，请关闭后重试。</p>
      <div v-else-if="comparisonParent && comparisonVersion" class="comparison-grid">
        <section aria-labelledby="comparison-parent-heading">
          <h3 id="comparison-parent-heading">父版本 V{{ comparisonParent.version_no }} · {{ comparisonParent.name }}</h3>
          <pre tabindex="0" aria-label="父版本简历正文">{{ comparisonParent.content || '（此版本没有可显示的正文）' }}</pre>
        </section>
        <section aria-labelledby="comparison-current-heading">
          <h3 id="comparison-current-heading">当前版本 V{{ comparisonVersion.version_no }} · {{ comparisonVersion.name }}</h3>
          <pre tabindex="0" aria-label="当前版本简历正文">{{ comparisonVersion.content || '（此版本没有可显示的正文）' }}</pre>
        </section>
      </div>
      <template #footer><el-button @click="comparisonDialog=false">关闭对比</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, ElTable, ElTableColumn, type InputInstance } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import { Refresh } from '@element-plus/icons-vue'
import FilePicker from '@/components/shared/FilePicker.vue'
import { isAxiosError } from 'axios'
import { useAuthStore } from '@/stores/auth'
import { useStudentProfileStore } from '@/stores/studentProfile'
import { resumeApi, type ReviewListItem, type ResumeVersion } from '@/student/api/resume'
import { formatCompactDateTime, formatDateTime, shortId } from '@/utils/format'
import { resumeReviewAction } from '@/student/utils/resumeReview'

const router = useRouter()
const _auth = useAuthStore()
const profileStore = useStudentProfileStore()
const loading = ref(false)
const selectedFile = ref<File | null>(null)
const fileError = ref('')
const uploadController = ref<AbortController>()
const uploadProgress = ref<number>()
const retryUpload = ref(false)
const uploadNotice = ref('')
onBeforeUnmount(() => uploadController.value?.abort())
watch(selectedFile, () => {
  retryUpload.value = false
  uploadNotice.value = ''
})
const history = ref<ReviewListItem[]>([])
const historyError = ref(false)
const historyLoading = ref(false)
const deleting = ref(false)
const reviewingId = ref('')
const versions = ref<ResumeVersion[]>([])
const versionError = ref(false)
const versionDialog = ref(false)
const comparisonDialog = ref(false)
const comparisonLoading = ref(false)
const comparisonError = ref(false)
const comparisonParent = ref<ResumeVersion | null>(null)
const comparisonVersion = ref<ResumeVersion | null>(null)
const comparisonTitle = ref('简历版本对比')
const versionSaving = ref(false)
const versionNameInput = ref<InputInstance>()
const versionContentInput = ref<InputInstance>()
const versionNameError = computed(() => versionForm.value.name.trim() ? '' : '请填写新版本名称')
const versionContentError = computed(() => versionForm.value.content.trim() ? '' : '请填写简历内容')
const versionForm = ref({ name: '修改稿', content: '', parentVersionId: '', parentName: '', parentVersionNo: 0, source: 'edited' as 'edited' | 'resume_review' | 'interview_report', sourceReviewId: '', sourceInterviewSessionId: '', suggestions: [] as string[] })
function validScore(value: unknown): value is number { return typeof value === 'number' && Number.isFinite(value) }
function versionStatusLabel(status?: string) {
  return ({ draft: '待审查', processing: '审查中', done: '已审查', failed: '审查失败' } as Record<string, string>)[status || 'draft'] || '待审查'
}
function versionStatusType(status?: string) {
  return status === 'done' ? 'success' : status === 'processing' ? 'warning' : status === 'failed' ? 'danger' : 'info'
}
function versionSourceLabel(version: ResumeVersion) {
  if (version.source === 'upload') return '原始上传'
  if (version.source === 'resume_review') return `由简历报告 #${shortId(version.source_review_id || '')} 生成`
  if (version.source === 'interview_report') return `由面试报告 ${version.source_interview_session_id ? `#${shortId(version.source_interview_session_id)}` : ''} 生成`
  if (version.parent_version_id) return `基于 V${versions.value.find(item => item.id === version.parent_version_id)?.version_no ?? '?'}`
  return '手动编辑'
}

async function handleUpload() {
  if (!selectedFile.value || loading.value) return
  const file = selectedFile.value
  fileError.value = ''
  uploadNotice.value = ''
  uploadProgress.value = undefined
  const controller = new AbortController()
  uploadController.value = controller
  loading.value = true
  try {
    if (await file.slice(0, 5).text() !== '%PDF-') {
      selectedFile.value = null
      fileError.value = '无法读取有效的 PDF 简历，请重新选择文件。'
      return
    }
    const { data } = await resumeApi.upload(file, {
      signal: controller.signal,
      onUploadProgress: ({ progress }) => {
        if (progress !== undefined) uploadProgress.value = Math.round(progress * 100)
      },
    })
    ElMessage.success('上传成功，AI 正在审查中...')
    await router.push(`/resume/${data.review_id}`)
  } catch (error) {
    if (controller.signal.aborted) {
      uploadNotice.value = '已取消等待上传。重新上传前可先刷新审查记录，确认是否已收到文件。'
    } else {
      const serverDetail = isAxiosError(error) ? error.response?.data?.detail : null
      fileError.value = typeof serverDetail === 'string' ? serverDetail : '上传失败，请检查网络后重试。'
    }
    retryUpload.value = true
  } finally {
    loading.value = false
    uploadController.value = undefined
  }
}

async function handleDelete(reviewId: string) {
  if (deleting.value) return
  deleting.value = true
  try {
    await ElMessageBox.confirm(
      '删除后无法恢复。如果这份简历已用于面试，关联将解除，面试记录和对话会保留，其中可能仍有简历内容。',
      '删除简历审查记录',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    )
  } catch {
    deleting.value = false
    return
  }
  try {
    await resumeApi.deleteReview(reviewId)
    history.value = history.value.filter(r => r.review_id !== reviewId)
    ElMessage.success('已删除')
  } catch (error) {
    const detail = isAxiosError(error) && typeof error.response?.data?.detail === 'string' ? error.response.data.detail : ''
    ElMessage.error(detail || '删除失败，请重试。')
  } finally { deleting.value = false }
}

async function fetchHistory() {
  if (historyLoading.value) return
  historyLoading.value = true
  historyError.value = false
  try {
    const { data } = await resumeApi.listReviews()
    history.value = data.items
  } catch { historyError.value = true } finally { historyLoading.value = false }
}

function openVersionEditor() { versionForm.value = { name: '修改稿', content: '', parentVersionId: '', parentName: '', parentVersionNo: 0, source: 'edited', sourceReviewId: '', sourceInterviewSessionId: '', suggestions: [] }; versionDialog.value = true }
async function editVersion(version: ResumeVersion) {
  try {
    const detail = (await resumeApi.getVersion(version.id)).data
    if (!detail.content?.trim()) { ElMessage.warning('该版本没有可编辑的正文，请先完成简历上传与内容提取。'); return }
    versionForm.value = {
      name: `${detail.name} 修改稿`, content: detail.content, parentVersionId: detail.id,
      parentName: detail.name, parentVersionNo: detail.version_no, source: 'edited',
      sourceReviewId: '', sourceInterviewSessionId: '', suggestions: [],
    }
    versionDialog.value = true
  } catch { ElMessage.error('版本内容加载失败，请重试。') }
}
async function openVersionComparison(version: ResumeVersion) {
  if (!version.parent_version_id) return
  comparisonDialog.value = true
  comparisonLoading.value = true
  comparisonError.value = false
  comparisonParent.value = null
  comparisonVersion.value = null
  comparisonTitle.value = `V${version.version_no} 与父版本对比`
  try {
    const [parent, current] = await Promise.all([
      resumeApi.getVersion(version.parent_version_id),
      resumeApi.getVersion(version.id),
    ])
    comparisonParent.value = parent.data
    comparisonVersion.value = current.data
  } catch { comparisonError.value = true }
  finally { comparisonLoading.value = false }
}
async function prepareReviewDraft(reviewId: string) {
  try {
    const { data } = await resumeApi.draftFromReview(reviewId)
    versionForm.value = {
      name: data.name, content: data.content, parentVersionId: data.parent_version_id || '',
      parentName: versions.value.find(item => item.id === data.parent_version_id)?.name || '',
      parentVersionNo: versions.value.find(item => item.id === data.parent_version_id)?.version_no || 0,
      source: 'resume_review', sourceReviewId: data.source_review_id || reviewId,
      sourceInterviewSessionId: '', suggestions: data.suggestions || [],
    }
    versionDialog.value = true
  } catch { ElMessage.error('修改稿生成失败；请确认报告已完成且关联简历版本。') }
}
async function saveVersion() {
  if (versionSaving.value) return
  if (versionNameError.value) return versionNameInput.value?.focus()
  if (versionContentError.value) return versionContentInput.value?.focus()
  versionSaving.value = true
  try {
    const { data } = await resumeApi.createVersion({
      name: versionForm.value.name.trim(), content: versionForm.value.content,
      source: versionForm.value.source, parent_version_id: versionForm.value.parentVersionId || null,
      source_review_id: versionForm.value.sourceReviewId || null,
      source_interview_session_id: versionForm.value.sourceInterviewSessionId || null,
    })
    versions.value.unshift(data)
    versionDialog.value = false
    ElMessage.success(`已保存 V${data.version_no}，原版本和审查报告均保留`)
  } catch { ElMessage.error('版本保存失败，请重试。') } finally { versionSaving.value = false }
}
async function reviewVersion(versionId: string) {
  if (reviewingId.value) return
  reviewingId.value = versionId
  try {
    const { data } = await resumeApi.reviewVersion(versionId)
    await router.push(`/resume/${data.review_id}`)
  } catch (error) {
    const detail = isAxiosError(error) && typeof error.response?.data?.detail === 'string' ? error.response.data.detail : ''
    ElMessage.error(detail || '重新审查发起失败，请重试。')
  } finally {
    reviewingId.value = ''
  }
}
async function fetchVersions() {
  versionError.value = false
  try { versions.value = (await resumeApi.listVersions()).data.items } catch { versionError.value = true }
}

onMounted(() => { void fetchHistory(); void fetchVersions(); if (_auth.user?.role === 'student') void profileStore.ensureLoaded() })
</script>

<style scoped>
.career-page { max-width: 1200px; margin: 0 auto; }
.page-intro { margin: 3px 0 24px; }
.intro-icon { flex: none; display: grid; place-items: center; width: 72px; height: 72px; border-radius: 18px; }
.intro-icon img { width: 60px; height: 60px; object-fit: contain; }
.intro-resume { background: #e4fbf6; }
.career-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; align-items: start; }
@media (min-width: 1280px) {
  .career-grid { grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.3fr); }
  .history-card { grid-column: 1 / -1; }
}
.career-card { min-width: 0; padding: clamp(18px, 2.5vw, 28px); border: 1px solid var(--edu-border); border-radius: 20px; background: var(--edu-surface); box-shadow: 0 8px 24px #345cde0a; }
.career-card h2 { margin: 0 0 18px; font-size: 18px; }
.profile-target-note { margin: -8px 0 14px; color: var(--edu-muted); font-size: 13px; }
.upload-card { border-color: #d7eee9; background: linear-gradient(135deg, #f1fcfa, #fff 58%); }
.panel-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 14px; }
.panel-heading h2 { margin: 0; }
.panel-sub { margin: 4px 0 0; color: var(--edu-muted); font-size: 13px; line-height: 1.5; }
.primary-action { min-height: 44px; min-width: 128px; margin-top: 16px; }
.record-id { color: var(--edu-muted); font-size: 12px; font-weight: 500; font-variant-numeric: tabular-nums; }
.score-text { color: var(--edu-ink); font-weight: 650; }
.load-error { margin: 4px 0 12px; color: var(--edu-danger); font-size: 14px; line-height: 1.7; }
.status-text { margin: 12px 0; color: var(--edu-muted); font-size: 14px; }
.empty-note { margin: 8px 0 0; padding: 10px 12px; border-radius: 10px; background: var(--edu-soft); color: var(--edu-muted); font-size: 13px; line-height: 1.65; }
.resume-upload :deep(.el-empty) { padding: 18px 0 8px; }
.version-list { display: grid; gap: 8px; }
.version-list article { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 12px; border: 1px solid var(--edu-border); border-radius: 12px; }
.version-info { min-width: 0; overflow-wrap: anywhere; }
.version-info strong { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; }
.version-list small { display: block; margin-top: 4px; color: var(--edu-muted); }
.version-actions { display: flex; gap: 4px; flex-wrap: wrap; }
.comparison-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.comparison-grid section { min-width: 0; }
.comparison-grid h3 { margin: 0 0 8px; font-size: 14px; overflow-wrap: anywhere; }
.comparison-grid pre { box-sizing: border-box; min-height: 240px; max-height: 58vh; overflow: auto; padding: 12px; margin: 0; border: 1px solid var(--edu-border); border-radius: 10px; background: #f8faff; color: var(--edu-ink); font: inherit; font-size: 13px; line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
.draft-source { margin: 0 0 12px; color: var(--edu-muted); font-size: 13px; }
.draft-suggestions { padding: 12px; margin-bottom: 14px; border-radius: 10px; background: #f5f7ff; color: #435270; }
.draft-suggestions ul { margin: 6px 0 0; padding-left: 20px; line-height: 1.6; }
.resume-history-mobile { display: none; }
.resume-history-mobile article { display: grid; gap: 6px; padding: 16px 0; border-bottom: 1px solid var(--edu-border); overflow-wrap: anywhere; }
.resume-history-mobile strong { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 15px; color: var(--edu-ink); }
.resume-history-mobile p { margin: 0; color: var(--edu-muted); font-size: 14px; }
.resume-history-mobile .mobile-score { color: var(--edu-ink); font-size: 15px; font-weight: 650; }
.mobile-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }
.mobile-actions .el-button { min-height: 44px; margin-left: 0; }
.remove-record { color: var(--edu-muted); }
.panel-heading .el-button.is-circle { width: 40px; height: 40px; min-width: 40px; min-height: 40px; padding: 0; flex: none; aspect-ratio: 1; }
.load-error .el-button { min-width: 44px; min-height: 44px; }
@media (max-width: 900px) {
  .comparison-grid { grid-template-columns: minmax(0, 1fr); }
  .resume-history-table { display: none; }
  .resume-history-mobile { display: block; }
  .page-intro h1 { font-size: 24px; }
  .page-intro p { font-size: 13px; }
  .intro-icon { width: 54px; height: 54px; border-radius: 14px; }
  .intro-icon img { width: 48px; height: 48px; }
}
</style>
