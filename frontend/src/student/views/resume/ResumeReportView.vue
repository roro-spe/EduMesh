<template>
  <div class="resume-report">
    <el-page-header @back="router.push('/resume')" title="返回" content="简历审查报告" />

    <div v-if="loading" style="margin-top: 24px">
      <el-skeleton :rows="10" animated />
    </div>

    <template v-else-if="review?.status === 'done'">
      <div class="review-overview">
        <el-card shadow="never">
          <h1>简历审查报告</h1>
          <p v-if="versionInfo" class="version-context">对应版本：V{{ versionInfo.version_no }} · {{ versionInfo.name }}</p>
          <p v-else-if="review.version_id" class="version-context">简历版本：{{ shortId(review.version_id) }}</p>
          <div class="score-overview">
            <ScoreChart v-if="totalPoints.length" kind="ring" :points="totalPoints" />
            <div><div class="total-score">{{ formatScore(review.weighted_score) }}</div>
              <div class="total-label">综合评分（满分 100）</div></div>
          </div>
          <p v-if="review.summary?.overall_comment" class="total-comment">{{ review.summary.overall_comment }}</p>
          <el-button class="practice-action" type="primary" @click="router.push({ path: '/interview', query: { review_id: review.review_id } })">基于这份简历练面试</el-button>
          <el-button v-if="review.version_id" class="practice-action" :loading="draftLoading" @click="prepareDraft">生成修改稿</el-button>
        </el-card>
        <el-card shadow="never">
          <h2>六维评分</h2>
          <ScoreChart v-if="radarPoints.length === 6" kind="radar" :points="radarPoints" />
          <p v-else class="total-label">部分维度暂无评分，完整评分后可查看雷达图。</p>
          <ol class="radar-values">
            <li v-for="(dim, i) in radarDimensions" :key="dim.key">{{ i + 1 }}. {{ dim.label }} <strong>{{ dim.value === null ? '暂无评分' : dim.value + ' 分' }}</strong></li>
          </ol>
        </el-card>
      </div>

      <!-- 问题清单 -->
      <el-card v-if="review.issues?.length" class="issues-card">
        <template #header>问题清单（按优先级排序）</template>
        <el-table class="issues-table" :data="sortedIssues" size="default">
          <el-table-column label="优先级" width="84">
            <template #default="{ row }">
              <el-tag :type="priorityType(row.priority)" size="small">{{ priorityLabel(row.priority) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="dimension" label="维度" width="104" />
          <el-table-column prop="description" label="问题描述" min-width="200" />
          <el-table-column prop="location" label="原文位置" width="150" />
          <el-table-column prop="suggestion" label="修改建议" min-width="200" />
        </el-table>
        <div class="issues-mobile"><article v-for="(issue, index) in sortedIssues" :key="index">
          <div class="issue-mobile-head"><strong>{{ issue.dimension }}</strong><el-tag :type="priorityType(issue.priority)" size="small">{{ priorityLabel(issue.priority) }}</el-tag></div>
          <p>{{ issue.description }}</p>
          <p v-if="issue.location">原文位置：{{ issue.location }}</p><p>建议：{{ issue.suggestion }}</p>
        </article></div>
      </el-card>

      <section v-if="orderedDimensions.length" class="dimension-list" aria-labelledby="dimension-heading">
        <h2 id="dimension-heading">维度详情</h2>
        <nav class="dimension-nav" aria-label="定位评分维度">
          <button v-for="dim in orderedDimensions" :key="dim.key" type="button" @click="locateDimension(dim.key)">{{ dim.dimension }}</button>
        </nav>
        <DimensionScoreCard v-for="dim in orderedDimensions" :key="dim.key" :id="'resume-dimension-' + dim.key"
          tabindex="-1" :dimension="dim.dimension" :score="validScore(dim.score) ? dim.score : null"
          :weight="validNumber(dim.weight) ? dim.weight : null" :issues="dim.issues" :suggestions="dim.suggestions"
          :open-by-default="validScore(dim.score) && dim.score < 60" />
      </section>

      <!-- 总结 -->
      <el-card v-if="review.summary">
        <template #header>综合建议</template>
        <el-row :gutter="16">
          <el-col :xs="24" :sm="12">
            <div class="summary-section">
              <div class="summary-title">亮点</div>
              <ul>
                <li v-for="(h, i) in review.summary.highlights" :key="i">{{ h }}</li>
              </ul>
            </div>
          </el-col>
          <el-col :xs="24" :sm="12">
            <div class="summary-section">
              <div class="summary-title">核心改进项</div>
              <ul>
                <li v-for="(c, i) in review.summary.core_improvements" :key="i">{{ c }}</li>
              </ul>
            </div>
          </el-col>
        </el-row>
        <div class="fit-assessment" v-if="review.summary.fit_assessment">
          <b>岗位匹配度评估：</b>{{ review.summary.fit_assessment }}
        </div>
      </el-card>
    </template>

    <el-card v-else-if="review?.status === 'processing'" style="margin-top: 16px; text-align: center">
      <el-icon class="is-loading" style="font-size: 32px; color: var(--edu-accent)"><Loading /></el-icon>
      <p>AI 正在审查中，请稍候...</p>
      <p style="color: var(--edu-muted); font-size: 13px">完成后可在历史记录中查看</p>
      <p v-if="transientError" style="color: #7a4b00; font-size: 13px">{{ transientError }}</p>
    </el-card>

    <el-card v-else-if="review?.status === 'failed'" style="margin-top: 16px; text-align: center">
      <el-result icon="error" title="审查失败" :sub-title="review?.error_msg || '请重新上传简历'">
        <template #extra>
          <el-button type="primary" @click="router.push('/resume')">重新上传</el-button>
        </template>
      </el-result>
    </el-card>
    <el-alert v-else-if="transientError" :title="transientError" type="warning" :closable="false" style="margin-top: 16px" />
    <el-dialog v-model="draftDialog" title="保存简历修改稿" width="min(680px, 94vw)">
      <p v-if="draft?.suggestions.length" class="draft-suggestions"><strong>审查建议</strong><ul><li v-for="(item, index) in draft.suggestions" :key="index">{{ item }}</li></ul></p>
      <el-form label-position="top"><el-form-item label="新版本名称"><el-input v-model="draftForm.name" maxlength="200" /></el-form-item><el-form-item label="简历内容"><el-input v-model="draftForm.content" type="textarea" :rows="12" maxlength="200000" show-word-limit /></el-form-item></el-form>
      <template #footer><el-button @click="draftDialog=false">取消</el-button><el-button type="primary" :loading="savingDraft" @click="saveDraft">保存为新版本</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, ref, onUnmounted, watch } from 'vue'
import { isAxiosError } from 'axios'
import { useRoute, useRouter } from 'vue-router'
import { ElTable, ElTableColumn } from 'element-plus'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/table-column/style/css'
import { Loading } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { resumeApi, type ReviewDetail, type ResumeDraft, type ResumeVersion } from '@/student/api/resume'
import DimensionScoreCard from '@/student/components/resume/DimensionScoreCard.vue'

const ScoreChart = defineAsyncComponent(() => import('@/components/shared/ScoreChart.vue'))
const route = useRoute()
const router = useRouter()
const loading = ref(true)
const review = ref<ReviewDetail | null>(null)
const versionInfo = ref<ResumeVersion | null>(null)
const draft = ref<ResumeDraft | null>(null)
const draftDialog = ref(false)
const draftLoading = ref(false)
const savingDraft = ref(false)
const draftForm = ref({ name: '', content: '' })
const dimensionLabels = [
  { key: 'project_depth', label: '项目深度' }, { key: 'tech_match', label: '技术匹配' },
  { key: 'expression', label: '表达' }, { key: 'structure', label: '结构' },
  { key: 'quantification', label: '量化' }, { key: 'authenticity', label: '真实性' },
]
const priorities = { high: 0, medium: 1, low: 2 }
const sortedIssues = computed(() => [...(review.value?.issues ?? [])]
  .sort((a, b) => (priorities[a.priority] ?? 3) - (priorities[b.priority] ?? 3)))
const orderedDimensions = computed(() => [...(review.value?.dimension_scores ?? [])]
  .sort((a, b) => (validScore(a.score) ? a.score : Infinity) - (validScore(b.score) ? b.score : Infinity)))
const radarDimensions = computed(() => dimensionLabels.map(dim => {
  const item = review.value?.dimension_scores?.find(score => score.key === dim.key)
  return { key: dim.key, label: item?.dimension || dim.label, value: validScore(item?.score) ? item.score : null }
}))
const radarPoints = computed(() => radarDimensions.value.flatMap(({ label, value }) => value === null ? [] : [{ label, value }]))
const totalPoints = computed(() => {
  const value = review.value?.weighted_score
  return validScore(value) ? [{ label: '综合评分', value }] : []
})
function validNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}
function validScore(value: unknown): value is number {
  return validNumber(value) && value >= 0 && value <= 100
}
function formatScore(value: unknown) { return validScore(value) ? value.toFixed(1) : '暂无评分' }
function shortId(value: string) { return value ? value.slice(0, 8) : '未知' }
function locateDimension(key: string) {
  const card = document.getElementById('resume-dimension-' + key)
  card?.scrollIntoView({ block: 'start' })
  card?.focus({ preventScroll: true })
}
const transientError = ref('')
let pollTimer: ReturnType<typeof setTimeout> | null = null
let active = true
let generation = 0

function priorityType(p: string) {
  if (p === 'high') return 'danger'
  if (p === 'medium') return 'warning'
  return 'info'
}

function priorityLabel(p: string) {
  if (p === 'high') return '高'
  if (p === 'medium') return '中'
  if (p === 'low') return '低'
  return p || '未分级'
}

function stopPoll() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null }
}

async function poll(id: string, current: number) {
  try {
    const { data } = await resumeApi.getReview(id)
    if (!active || current !== generation) return
    review.value = data
    if (data.status === 'done' && data.version_id) {
      try { versionInfo.value = (await resumeApi.getVersion(data.version_id)).data } catch { versionInfo.value = null }
    }
    transientError.value = ''
    if (data.status === 'processing') pollTimer = setTimeout(() => poll(id, current), 5_000)
  } catch (error) {
    if (!active || current !== generation) return
    const status = isAxiosError(error) ? error.response?.status : undefined
    if (status === 401 || status === 403 || status === 404) {
      review.value = null
      transientError.value = status === 404 ? '报告不存在或已删除。' : '无权查看此报告，请重新登录后重试。'
    } else {
      transientError.value = '服务暂时不可用，正在自动重试。'
      pollTimer = setTimeout(() => poll(id, current), 5_000)
    }
  } finally {
    if (active && current === generation) loading.value = false
  }
}
async function prepareDraft() {
  if (!review.value || draftLoading.value) return
  draftLoading.value = true
  try {
    draft.value = (await resumeApi.draftFromReview(review.value.review_id)).data
    draftForm.value = { name: draft.value.name, content: draft.value.content }
    draftDialog.value = true
  } catch { ElMessage.error('修改稿生成失败；请确认报告已关联简历版本。') }
  finally { draftLoading.value = false }
}
async function saveDraft() {
  if (!draft.value || savingDraft.value) return
  if (!draftForm.value.name.trim() || !draftForm.value.content.trim()) { ElMessage.warning('请填写版本名称和简历内容。'); return }
  savingDraft.value = true
  try {
    const { data } = await resumeApi.createVersion({
      name: draftForm.value.name.trim(), content: draftForm.value.content,
      source: draft.value.source, parent_version_id: draft.value.parent_version_id,
      source_review_id: draft.value.source_review_id,
    })
    draftDialog.value = false
    ElMessage.success(`已保存 V${data.version_no}，原版本和报告均保留`)
    await router.push('/resume')
  } catch { ElMessage.error('保存修改稿失败，请重试。') }
  finally { savingDraft.value = false }
}
watch(() => route.params.reviewId, id => {
  stopPoll()
  const current = ++generation
  review.value = null
  transientError.value = ''
  loading.value = true
  if (typeof id === 'string' && id) void poll(id, current)
  else { loading.value = false; transientError.value = '报告编号无效。' }
}, { immediate: true })
onUnmounted(() => { active = false; generation++; stopPoll() })
</script>

<style scoped>
.resume-report { max-width: 1200px; margin: 0 auto; }
.review-overview { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 16px 0; }
.review-overview h1, .review-overview h2, .dimension-list h2 { margin: 0 0 8px; font-size: 20px; }
.score-overview { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.practice-action, .dimension-nav button { min-height: 44px; }
.practice-action { margin-top: 12px; max-width: 100%; }
.radar-values { display: flex; flex-wrap: wrap; gap: 8px 14px; padding: 0; margin: 8px 0 0; list-style: none; color: #526580; font-size: 14px; }
.dimension-nav { display: flex; flex-wrap: wrap; gap: 6px; }
.dimension-nav button { background: #eef3ff; color: #294dbe; border: 1px solid #dce6fa; border-radius: 10px; padding: 0 10px; cursor: pointer; }
.dimension-list { display: grid; gap: 16px; margin-bottom: 16px; }
.issues-card { margin-bottom: 16px; overflow: hidden; }
.total-score { font-size: clamp(36px, 6vw, 56px); font-weight: 700; color: #345cde; line-height: 1.15; overflow-wrap:anywhere; }
.total-label { font-size: 14px; color: #5b6d88; margin: 4px 0 8px; }
.total-comment { font-size: 14px; line-height:1.7; color: #435270; max-width: 600px; margin: 0; overflow-wrap: anywhere; }
.summary-section { margin-bottom: 12px; }
.summary-title { font-weight: 600; margin-bottom: 6px; }
.summary-section ul { padding-left: 20px; margin: 0; font-size: 14px; line-height: 1.8; }
.fit-assessment { margin-top: 12px; font-size: 14px; color: #435270; line-height: 1.7; }
.issues-mobile { display: none; }
.issues-mobile article { padding: 14px 0; border-bottom: 1px solid var(--edu-border); overflow-wrap: anywhere; line-height: 1.65; }
.issue-mobile-head { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.issues-mobile p { margin: 6px 0; font-size: 14px; color: var(--edu-ink); }
@media (max-width: 850px) { .review-overview { grid-template-columns: minmax(0, 1fr); } .issues-table { display: none; } .issues-mobile { display: block; } }
</style>
