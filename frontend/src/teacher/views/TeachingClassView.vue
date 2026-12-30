<template>
  <div class="teaching-page">
    <header class="page-heading">
      <h1>班级学情</h1>
      <el-button :icon="Refresh" :loading="loading || detailLoading || reportLoading" @click="refresh">刷新</el-button>
    </header>

    <p v-if="listError" role="alert">班级加载失败。<el-button text @click="refresh">重试</el-button></p>
    <section v-else class="teaching-panel" aria-labelledby="class-heading">
      <div class="section-heading class-card-head">
        <h2 id="class-heading">班级与课程</h2>
        <el-button type="primary" plain :icon="Plus" :disabled="loading || creating || showCreate" @click="startCreateClass">新建班级</el-button>
      </div>
      <label v-if="classes.length && !showCreate" class="field">当前班级
        <select aria-label="当前班级" :value="selectedId" :disabled="creating" @change="selectClass">
          <option v-for="item in classes" :key="item.id" :value="item.id">{{ item.name }} · {{ titles[item.course_id] || courseName(item.course_id) }}</option>
        </select>
      </label>
      <p v-else-if="!classes.length && !loading">还没有班级。创建班级后，用邀请链接收集学生名单。</p>
      <details :key="showCreate ? 'create-class' : 'manage-class'" :open="showCreate || !classes.length || Boolean(selectedId)">
        <summary>{{ showCreate ? '创建班级' : selectedId ? '管理班级课程' : '创建班级' }}</summary>
        <div class="class-editor-box">
          <p v-if="!courses.length && !loading" class="hint editor-hint">请先在 <RouterLink to="/teacher/courses">课程管理</RouterLink> 保存一份课程草稿。</p>
          <p v-else class="hint editor-hint">选择课程用于建立班级。新建课程还需在 <RouterLink to="/teacher/courses">课程管理</RouterLink> 发布到本班，学生才能查看。</p>
          <form class="class-course-form" @submit.prevent="createClass">
            <label class="field class-name-field">
              <span>班级名称</span>
              <input :value="selectedId && !showCreate && detail ? detail.name : name"
                :readonly="Boolean(selectedId) && !showCreate"
                :class="{ 'readonly-input': Boolean(selectedId) && !showCreate }"
                maxlength="120" required :aria-invalid="(showCreate || !selectedId) && !name.trim()" @input="name = ($event.target as HTMLInputElement).value" />
              <small v-if="(showCreate || !selectedId) && !name.trim()" class="hint">请填写班级名称</small>
              <small v-if="Boolean(selectedId) && !showCreate" class="hint">修改班级关联课程无需更改班级名称</small>
            </label>
            <div class="course-field-block">
              <div class="course-field-head">
                <span id="course-list-label" class="course-field-label">课程（可多选）</span>
                <span class="selected-count-badge">已选 {{ courseSelection.length }} 门</span>
              </div>
              <p v-if="courses.length && !courseSelection.length" class="hint">请至少选择一门课程</p>
              <div class="course-picker-wrap">
                <div v-if="courses.length" class="course-chip-grid" role="group" aria-labelledby="course-list-label">
                  <button v-for="course in courses" :key="`chip-${course}`" type="button"
                    class="course-chip" :disabled="creating" :class="{ selected: courseSelection.includes(course) }"
                    :aria-pressed="courseSelection.includes(course)" @click="toggleCourseChip(course)">
                    <el-icon v-if="courseSelection.includes(course)" class="chip-check"><Check /></el-icon>
                    <span>{{ titles[course] || courseName(course) }}</span>
                  </button>
                </div>
              </div>
            </div>
            <div class="class-form-actions">
              <el-button type="primary" native-type="submit" :loading="creating" :disabled="(showCreate || !selectedId ? !name.trim() : detailLoading || !detail) || !courseSelection.length">
                {{ selectedId && !showCreate ? '保存课程选择' : '创建班级' }}
              </el-button>
              <el-button v-if="showCreate && classes.length" :disabled="creating" @click="cancelCreateClass">取消</el-button>
            </div>
          </form>
        </div>
      </details>
    </section>

    <div v-if="detailLoading" class="teaching-panel" role="status"><el-skeleton :rows="4" animated /></div>
    <p v-else-if="detailError" role="alert">无法读取该班级。<el-button text @click="loadDetail">重试</el-button></p>
    <template v-else-if="detail && !showCreate">
      <section class="teaching-panel" aria-labelledby="roster-heading">
        <div class="section-heading">
          <h2 id="roster-heading">已加入学生 · {{ detail.members.length }} 人</h2>
          <RouterLink class="edu-link-pill" to="/teacher/exams">去试卷管理</RouterLink>
        </div>
        <div class="inline-form invite-row">
          <label v-if="inviteUrl" class="field invite">学生邀请链接<input readonly :value="inviteUrl" @focus="selectInvite" /></label>
          <span v-else id="invite-help" class="hint">邀请链接不可用。请管理员配置公开站点地址（VITE_PUBLIC_SITE_URL）并检查接口地址。</span>
          <el-button :disabled="!inviteUrl" :aria-describedby="!inviteUrl ? 'invite-help' : undefined" class="invite-copy-btn" @click="copyInvite">复制邀请链接</el-button>
        </div>
        <p class="hint">学生登录后自行确认加入。发布班级试卷时会锁定应交名单，后来加入的学生从下一张班级试卷开始参与。</p>
        <label v-if="detail.progress_courses.length" class="field">学习进度课程
          <select aria-label="学习进度课程" :value="detail.progress_course_id" @change="selectProgress">
            <option v-for="item in detail.progress_courses" :key="item.id" :value="item.id">
              {{ item.title || courseName(item.id) }}{{ item.total ? ' · 共 ' + item.total + ' 章' : '' }}
            </option>
          </select>
        </label>
        <p v-else class="hint">本班暂无已发布课程。<RouterLink to="/teacher/courses">去发布课程</RouterLink></p>
        <p v-if="!detail.members.length">还没有学生加入。</p>
        <div v-else class="table-scroll desktop-progress-table">
          <table><thead><tr><th scope="col">学生</th><th scope="col">已记录完成章节</th><th scope="col">进行中章节</th></tr></thead>
            <tbody><tr v-for="member in detail.members" :key="member.id">
              <th scope="row">{{ member.username }}</th><td>{{ member.completed_chapters }}</td><td>{{ member.ongoing_chapters }}</td>
            </tr></tbody>
          </table>
        </div>
        <div v-if="detail.members.length" class="mobile-progress-cards">
          <article v-for="member in detail.members" :key="`m-${member.id}`">
            <strong>{{ member.username }}</strong>
            <span>已完成 {{ member.completed_chapters }} 章 · 进行中 {{ member.ongoing_chapters }} 章</span>
          </article>
        </div>
      </section>

      <section class="teaching-panel" aria-labelledby="exam-heading">
        <h2 id="exam-heading">班级试卷</h2>
        <p v-if="!detail.exams.length">还没有班级试卷。在试卷管理发布草稿时选择本班级。</p>
        <template v-else>
          <label class="field">试卷<select aria-label="试卷" :value="examId" @change="selectExam">
            <option v-for="paper in detail.exams" :key="paper.id" :value="paper.id">{{ paper.title }}</option>
          </select></label>
          <p v-if="reportLoading" role="status">正在读取试卷学情…</p>
          <p v-else-if="reportError" role="alert">试卷学情加载失败。<el-button text @click="loadReport">重试</el-button></p>
          <template v-else-if="report">
            <p v-if="report.course_id">所属课程 · {{ titles[report.course_id] || courseName(report.course_id) }}</p>
            <div v-else class="course-confirmation">
              <p class="hint">课程待确认。确认课程后才可布置补学。</p>
              <template v-if="detail.progress_courses.length">
                <label class="field">历史试卷所属课程
                  <select v-model="examCourseId" aria-label="历史试卷所属课程" :disabled="confirmingCourse">
                    <option disabled value="">请选择课程</option>
                    <option v-for="course in detail.progress_courses" :key="course.id" :value="course.id">
                      {{ course.title || courseName(course.id) }}
                    </option>
                  </select>
                </label>
                <el-button :loading="confirmingCourse" :disabled="!examCourseId" @click="confirmExamCourse">确认试卷课程</el-button>
              </template>
              <p v-else class="hint">本班暂无可关联课程。</p>
            </div>
            <dl class="counts">
              <div><dt>应交</dt><dd>{{ report.expected }}</dd></div>
              <div><dt>已交</dt><dd>{{ report.submitted }}</dd></div>
              <div><dt>未交</dt><dd>{{ report.expected - report.submitted }}</dd></div>
              <div><dt>已发布成绩</dt><dd>{{ report.published }}</dd></div>
            </dl>
            <div v-if="report.stats?.graded_count" class="score-summary">
              <dl class="counts">
                <div><dt>平均分</dt><dd>{{ report.stats.avg_score ?? '—' }}</dd></div>
                <div><dt>最高分</dt><dd>{{ report.stats.max_score ?? '—' }}</dd></div>
                <div><dt>最低分</dt><dd>{{ report.stats.min_score ?? '—' }}</dd></div>
                <div><dt>及格率</dt><dd>{{ report.stats.pass_rate == null ? '—' : `${(report.stats.pass_rate * 100).toFixed(1)}%` }}</dd></div>
              </dl>
            </div>
            <div class="section-heading">
              <el-button size="small" :loading="exporting" @click="exportCsv">导出成绩 CSV</el-button>
            </div>
            <details><summary>查看应交名单</summary>
              <ul class="roster">
                <li v-for="member in report.roster" :key="member.student_id">
                  <span>{{ member.username }} · {{ submissionStatus(member.status) }}<template v-if="member.status === 'published' && member.score != null && member.full_score != null"> · {{ member.score }} / {{ member.full_score }} 分</template></span>
                  <RouterLink v-if="member.status === 'pending_review' && member.submission_id"
                    :to="{ name: 'teacher-exam-review', query: { submission_id: member.submission_id } }">复核答卷</RouterLink>
                </li>
              </ul>
            </details>
            <h3>已发布成绩的薄弱点</h3>
            <p v-if="!report.weak_points.length">{{ report.published ? '暂无带知识点标签的失分题。' : '成绩发布后，这里会汇总失分知识点。' }}</p>
            <ul v-else class="weak-points">
              <li v-for="point in report.weak_points" :key="point.tag">
                <div><strong>{{ point.tag }}</strong>
                  <small v-if="!report.course_id">请先确认试卷所属课程，再布置补学。</small>
                  <small v-else-if="!point.eligible_students">当前没有可复测的客观错题，暂不能布置补学。</small>
                  <small>{{ point.affected_students }} 人失分 · {{ point.wrong_count }} 次题目失分 · {{ point.eligible_students }} 人有可复测客观错题</small>
                </div>
                <el-button :disabled="!report.course_id || !point.eligible_students || Boolean(assigning)"
                  :loading="assigning === point.tag" @click="confirmRemediation(point)">
                  {{ report.remediation.some(item => item.tag === point.tag) ? '向新增符合条件学生布置' : '布置补学与复测' }}
                </el-button>
              </li>
            </ul>
            <template v-if="report.remediation.length">
              <h3>教师布置的补学结果</h3>
              <p class="hint">复测对比取每位学生首次完成的原错题复测，仅汇总已有结果的学生。</p>
              <div class="table-scroll">
                <table><thead><tr><th scope="col">知识点</th><th scope="col">已布置</th><th scope="col">已完成任务</th><th scope="col">已复测</th><th scope="col">平均得分率变化</th></tr></thead>
                  <tbody><tr v-for="item in report.remediation" :key="item.tag">
                    <th scope="row">{{ item.tag }}</th><td>{{ item.assigned }}</td><td>{{ item.completed }}</td><td>{{ item.retested }}</td>
                    <td>{{ item.mean_delta == null ? '暂无可比较结果' : deltaText(item.mean_delta) }}</td>
                  </tr></tbody>
                </table>
              </div>
            </template>
          </template>
        </template>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Check, Plus, Refresh } from '@element-plus/icons-vue'
import { teachingApi, type ClassDetail, type ClassExamReport, type TeachingClass } from '@/teacher/api/teaching'
import { publicSiteLink } from '@/utils/url'
import { courseName } from '@/utils/courseNames'

const route = useRoute()
const router = useRouter()
const classes = ref<TeachingClass[]>([])
const courses = ref<string[]>([])
const titles = ref<Record<string, string>>({})
const detail = ref<ClassDetail>()
const report = ref<ClassExamReport>()
const name = ref('')
const examCourseId = ref('')
const courseSelection = ref<string[]>([])
const loading = ref(false)
const detailLoading = ref(false)
const reportLoading = ref(false)
const creating = ref(false)
const assigning = ref('')
const exporting = ref(false)
const confirmingCourse = ref(false)
const listError = ref(false)
const detailError = ref(false)
const reportError = ref(false)
const showCreate = ref(false)
const selectedId = computed(() => typeof route.query.class_id === 'string' ? route.query.class_id : '')
const progressId = computed(() => typeof route.query.course_id === 'string' ? route.query.course_id : '')
const examId = computed(() => typeof route.query.exam_id === 'string' ? route.query.exam_id : '')
const inviteUrl = computed(() => detail.value
  ? publicSiteLink(router.resolve({ name: 'join-class', params: { classId: detail.value.id } }).href)
  : '')
let detailRequest = 0
let reportRequest = 0

async function loadReport() {
  const request = ++reportRequest
  report.value = undefined
  examCourseId.value = ''
  reportError.value = false
  reportLoading.value = Boolean(examId.value)
  if (!examId.value) return
  try {
    const { data } = await teachingApi.report(examId.value)
    if (request === reportRequest && data.id === examId.value) {
      report.value = data
      const options = detail.value?.progress_courses ?? []
      if (!data.course_id && options.length === 1) examCourseId.value = options[0].id
    }
  } catch {
    if (request === reportRequest) reportError.value = true
  } finally {
    if (request === reportRequest) reportLoading.value = false
  }
}

async function loadDetail() {
  const request = ++detailRequest
  detail.value = undefined
  detailError.value = false
  detailLoading.value = Boolean(selectedId.value)
  if (!selectedId.value) return
  try {
    const { data } = await teachingApi.detail(selectedId.value, progressId.value)
    if (request !== detailRequest || data.id !== selectedId.value) return
    detail.value = data
    if (!showCreate.value) courseSelection.value = [...(data.course_ids ?? [])]
    if (!data.exams.some(paper => paper.id === examId.value)) {
      const first = data.exams[0]?.id
      if (first || examId.value) await router.replace({ query: { ...route.query, class_id: data.id, exam_id: first } })
    } else {
      await loadReport()
    }
  } catch {
    if (request === detailRequest) detailError.value = true
  } finally {
    if (request === detailRequest) detailLoading.value = false
  }
}

async function refresh() {
  loading.value = true
  listError.value = false
  try {
    const { data } = await teachingApi.list()
    classes.value = data.items
    courses.value = data.courses
    titles.value = data.course_titles ?? {}
    if (!selectedId.value && !showCreate.value && classes.value[0]) await router.replace({ query: { class_id: classes.value[0].id } })
    else await loadDetail()
  } catch {
    listError.value = true
  } finally {
    loading.value = false
  }
}

function toggleCourseChip(course: string) {
  if (courseSelection.value.includes(course)) {
    courseSelection.value = courseSelection.value.filter(id => id !== course)
  } else {
    courseSelection.value = [...courseSelection.value, course]
  }
}

function startCreateClass() {
  if (showCreate.value) return
  showCreate.value = true
  name.value = ''
  courseSelection.value = []
}

function cancelCreateClass() {
  showCreate.value = false
  courseSelection.value = [...(detail.value?.course_ids ?? [])]
}

function selectClass(event: Event) {
  void router.replace({ query: { class_id: (event.target as HTMLSelectElement).value } })
}

function selectProgress(event: Event) {
  void router.replace({ query: { ...route.query, course_id: (event.target as HTMLSelectElement).value } })
}

function selectExam(event: Event) {
  void router.replace({ query: { ...route.query, exam_id: (event.target as HTMLSelectElement).value } })
}

async function createClass() {
  const creatingNew = showCreate.value || !selectedId.value
  if (creating.value || !courseSelection.value.length || (creatingNew ? !name.value.trim() : !detail.value)) return
  creating.value = true
  try {
    if (!creatingNew) {
      const { data: updated } = await teachingApi.updateCourses(selectedId.value, courseSelection.value)
      const currentClass = classes.value.find(item => item.id === selectedId.value)
      if (currentClass && updated?.course_ids?.length) {
        currentClass.course_ids = [...updated.course_ids]
        currentClass.course_id = updated.course_ids[0]
      }
      if (progressId.value && !courseSelection.value.includes(progressId.value)) {
        await router.replace({ query: { ...route.query, course_id: undefined } })
      } else await loadDetail()
      ElMessage.success('班级课程已保存')
    } else {
      const { data } = await teachingApi.create(name.value.trim(), courseSelection.value)
      classes.value.unshift(data)
      name.value = ''
      showCreate.value = false
      await router.replace({ query: { class_id: data.id } })
      ElMessage.success('班级已创建')
    }
  } catch {
    ElMessage.error(creatingNew ? '班级创建失败，请核对课程后重试' : '班级课程保存失败，请重试')
  } finally {
    creating.value = false
  }
}

function selectInvite(event: FocusEvent) { (event.target as HTMLInputElement).select() }

async function copyInvite() {
  if (!inviteUrl.value) return
  try {
    await navigator.clipboard.writeText(inviteUrl.value)
    ElMessage.success('邀请链接已复制')
  } catch {
    ElMessage.info('请在邀请链接输入框中手动复制')
  }
}

async function confirmRemediation(point: ClassExamReport['weak_points'][number]) {
  const id = report.value?.id
  if (!id || assigning.value || !report.value?.course_id) return
  try {
    await ElMessageBox.confirm(
      `为本卷“${point.tag}”有客观错题的 ${point.eligible_students} 名学生布置学习任务。已有同类教师任务会保留。`,
      '确认布置补学与复测',
      { confirmButtonText: '确认布置', cancelButtonText: '取消', autofocus: false },
    )
  } catch { return }
  if (report.value?.id !== id || assigning.value) return
  assigning.value = point.tag
  try {
    const { data } = await teachingApi.assignRemediation(id, point.tag)
    ElMessage.success(data.created ? `已新增 ${data.created} 项学习任务` : '符合条件的学生已收到此任务')
    if (examId.value === id) await loadReport()
  } catch {
    ElMessage.error('布置失败，请刷新试卷学情后重试')
  } finally {
    assigning.value = ''
  }
}

async function confirmExamCourse() {
  const current = report.value
  const course = detail.value?.progress_courses.find(item => item.id === examCourseId.value)
  if (!current || current.course_id || !course || confirmingCourse.value) return
  confirmingCourse.value = true
  try {
    await ElMessageBox.confirm(`将把「${current.title}」关联到「${course.title || courseName(course.id)}」。确认后不能更改。`, '确认历史试卷课程', {
      confirmButtonText: '确认关联', cancelButtonText: '取消', type: 'warning', autofocus: false,
    })
  } catch { confirmingCourse.value = false; return }
  try {
    if (report.value?.id !== current.id) return
    await teachingApi.confirmExamCourse(current.id, course.id)
    if (examId.value === current.id) await loadReport()
    ElMessage.success('试卷课程已确认')
  } catch { ElMessage.error('试卷课程确认失败，请刷新后重试') }
  finally { confirmingCourse.value = false }
}

function submissionStatus(status: string | null) {
  return ({
    ai_processing: '批改中', pending_review: '待复核', submitted: '可重交', reviewed: '已复核', published: '已发布成绩',
  } as Record<string, string>)[status ?? ''] ?? '未交'
}

async function exportCsv() {
  const current = report.value
  if (!current || exporting.value) return
  exporting.value = true
  try {
    const { data } = await teachingApi.exportReport(current.id)
    const url = URL.createObjectURL(data)
    const link = document.createElement('a')
    link.href = url
    link.download = `${current.title}-成绩.csv`
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error('导出成绩失败，请稍后重试')
  } finally {
    exporting.value = false
  }
}

function deltaText(value: number) {
  return `${value > 0 ? '+' : ''}${value.toFixed(1)} 个百分点`
}

watch([selectedId, progressId], () => { void loadDetail() })
watch(examId, () => { if (detail.value?.id === selectedId.value) void loadReport() })
onMounted(refresh)
</script>

<style scoped>
.teaching-page { max-width: 1120px; margin: 0 auto; color: var(--edu-ink); display: grid; gap: 16px; }
.page-heading, .section-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.class-card-head { margin-bottom: 12px; }
.class-card-head h2 { margin: 0; }
.teaching-panel { border: 1px solid var(--edu-border); border-radius: 14px; background: var(--edu-surface); padding: clamp(14px, 3vw, 22px); }
h1, h2 { margin: 0 0 12px; }
h2 { font-size: 18px; }
h3 { font-size: 16px; margin: 20px 0 10px; }
.inline-form { display: flex; align-items: end; gap: 10px; flex-wrap: wrap; margin: 12px 0; }
.invite-copy-btn { min-height: 44px; }
.field { display: grid; gap: 6px; font-size: 14px; width: min(100%, 440px); }
.field input, .field select { min-height: 44px; padding: 6px 12px; border: 1px solid var(--edu-border); border-radius: 10px; background-color: var(--edu-surface); color: inherit; font: inherit; min-width: 0; box-sizing: border-box; }
.class-editor-box { margin-top: 10px; padding: 16px; border: 1px solid var(--edu-border); border-radius: 12px; background: #f8fbfb; display: grid; gap: 14px; }
.editor-hint { margin: 0; }
.class-course-form { display: grid; gap: 16px; }
.class-name-field { width: min(100%, 400px); }
.class-name-field input { height: 44px; padding: 0 12px; }
.class-name-field input.readonly-input { background: #f1f5f9; color: var(--edu-muted); }
.course-field-block { display: grid; gap: 8px; }
.course-field-head { display: flex; align-items: center; justify-content: flex-start; flex-wrap: wrap; gap: 8px; }
.course-field-label { font-size: 14px; font-weight: 600; color: var(--edu-ink); }
.selected-count-badge { display: inline-flex; align-items: center; height: 22px; padding: 0 8px; border-radius: 999px; background: var(--edu-soft); color: var(--edu-accent); font-size: 12px; font-weight: 600; }
.course-picker-wrap { position: relative; }
.course-chip-grid { display: flex; flex-wrap: wrap; gap: 8px; }
.course-chip { max-width: 100%; overflow-wrap: anywhere; display: inline-flex; align-items: center; gap: 6px; min-height: 38px; padding: 6px 14px; border: 1px solid var(--edu-border); border-radius: 10px; background: var(--edu-surface); color: var(--edu-ink); font-size: 13.5px; cursor: pointer; transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease, transform 120ms ease; }
.course-chip:hover { border-color: var(--edu-accent); background: #f0f9f8; }
.course-chip:active { transform: scale(.98); }
.course-chip.selected { background: var(--edu-soft); border-color: var(--edu-accent); color: var(--edu-accent); font-weight: 600; }
.chip-check { font-size: 14px; }
.class-form-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.class-form-actions .el-button { min-height: 40px; margin-left: 0; }
.mobile-progress-cards { display: none; gap: 8px; margin-top: 10px; }
.mobile-progress-cards article { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 10px 12px; border: 1px solid var(--edu-border); border-radius: 10px; font-size: 14px; }
.mobile-progress-cards span { color: var(--edu-muted); font-size: 13px; }
@media (max-width: 640px) {
  .desktop-progress-table { display: none; }
  .mobile-progress-cards { display: grid; }
}
.course-confirmation .el-button { margin-top: 8px; }
.invite { width: min(100%, 620px); }
details { margin-top: 12px; }
summary, a { color: var(--edu-accent); }
summary { cursor: pointer; width: fit-content; }
.hint, small { color: var(--edu-muted); font-size: 13px; }
.counts { display: grid; grid-template-columns: repeat(auto-fit, minmax(100px, 1fr)); gap: 8px; }
.counts div { border-radius: 10px; padding: 10px 12px; background: var(--edu-soft); }
.counts dd { margin: 4px 0 0; font-size: 24px; font-weight: 650; }
.weak-points, .roster { padding: 0; list-style: none; }
.weak-points li, .roster li { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 10px 0; border-bottom: 1px solid var(--edu-border); }
.weak-points small { display: block; margin-top: 3px; }
.table-scroll { overflow: auto; }
table { width: 100%; border-collapse: collapse; text-align: left; }
th, td { padding: 9px; border-bottom: 1px solid var(--edu-border); }
</style>
