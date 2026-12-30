<template>
  <section class="courses-page" aria-labelledby="course-heading">
    <header class="row">
      <div>
        <h1 id="course-heading">{{ editing ? (current ? '编辑课程' : '新建课程') : '课程管理' }}</h1>
        <p>{{ editing ? '保存草稿不会改变学生正在学习的版本。' : '编写章节、导入讲义，并将课程发布到你负责的班级。' }}</p>
      </div>
      <el-button v-if="editing" :disabled="busy" @click="back">返回课程列表</el-button>
      <el-button v-else type="primary" :disabled="busy" @click="open()">新建课程</el-button>
    </header>
    <div v-if="error" class="failure" role="alert">{{ error }}
      <el-button v-if="!editing" text @click="load">重试</el-button>
    </div>
    <div v-if="importController" role="status" class="actions">
      <progress :value="importProgress" max="100" aria-label="讲义上传进度" />
      {{ importProgress === 100 ? '正在解析讲义…' : '正在上传讲义…' }}
      <el-button @click="importController.abort()">{{ importProgress === 100 ? '取消等待' : '取消上传' }}</el-button>
    </div>
    <template v-if="!editing">
      <div v-if="busy" class="panel" role="status"><el-skeleton :rows="4" animated /></div>
      <div v-else-if="!courses.length && !error" class="panel empty">
        <img src="@/assets/tool-course.svg" alt="" />
        <h2>还没有创建课程</h2>
        <p>从一份讲义或一个章节开始。保存草稿后，就可以为课程创建班级。</p>
      </div>
      <CourseFilters v-else-if="courses.length" v-slot="{ results }" managed :items="courses" :rooms="classes">
      <div class="course-grid">
        <article v-for="course in results" :key="course.id" class="panel course">
          <div class="row"><span class="badge" :class="{ live: course.is_published }">{{ status(course) }}</span>
            <small>{{ new Date(course.updated_at).toLocaleDateString() }} 更新</small></div>
          <h2>{{ course.title }}</h2>
          <p>{{ course.chapter_count }} 个章节 · {{ course.is_published ? '已发布到 ' + course.class_ids.length + ' 个班级' : '仅自己可见' }}</p>
          <div class="actions">
            <el-button type="primary" plain @click="open(course)">编辑与发布</el-button>
            <RouterLink v-if="course.is_published" class="edu-link-pill" :to="{ path: '/teacher/classes', query: { class_id: course.class_ids[0], course_id: course.id } }">查看学情</RouterLink>
          </div>
        </article>
      </div>
      </CourseFilters>
      <p class="hint">已有公共课程仍在 <RouterLink to="/courses">课程目录</RouterLink> 中，管理操作仅针对自己创建的课程。</p>
    </template>
    <fieldset v-else :disabled="busy" class="editor">
      <div class="main-column">
        <section class="panel">
          <div class="row"><h2>课程信息</h2><span v-if="current" class="badge" :class="{ live: current.is_published }">{{ status(current) }}</span></div>
          <label>课程名称<input ref="titleInput" v-model="draft.title" required :aria-invalid="!draft.title.trim()" aria-describedby="course-title-hint" placeholder="例如，数据库原理与实践" maxlength="120" /></label>
          <small id="course-title-hint" class="hint">{{ !draft.title.trim() ? '请填写课程名称' : '' }}</small>
          <label>课程简介<textarea v-model="draft.description" rows="2" maxlength="1000" placeholder="介绍学习目标与课程安排（选填）"></textarea></label>
        </section>
        <section class="panel">
          <div class="row">
            <h2>章节内容 · {{ draft.chapters.length }}</h2>
            <div class="actions">
              <input ref="picker" hidden type="file" accept=".pdf,.md,.markdown" aria-label="讲义文件" @change="importFile" />
              <el-button :disabled="busy" @click="picker?.click()">导入讲义</el-button>
              <el-button v-if="retryFile" :disabled="busy" @click="uploadHandout(retryFile)">重试导入</el-button>
              <el-button :disabled="busy || draft.chapters.length >= 80" @click="addChapter">添加章节</el-button>
            </div>
          </div>
          <p class="hint">支持 10 MB 以内的文字版 PDF 和 UTF-8 Markdown，按页或标题追加。每门课程最多 80 章、30 万字。</p>
          <p v-if="!draft.chapters.length" class="placeholder">添加章节后，可以在这里修改标题、正文和顺序。</p>
          <section v-else class="chapter-editor">
            <label>编辑章节
              <select v-model.number="index" aria-label="编辑章节">
                <option v-for="(item, position) in draft.chapters" :key="item.id" :value="position">
                  第 {{ position + 1 }} 章 · {{ item.title || '未命名章节' }}
                </option>
              </select>
            </label>
            <template v-if="chapter">
              <label>章节标题<input ref="chapterTitle" v-model="chapter.title" maxlength="160" placeholder="输入本章标题" /></label>
              <label>章节正文<textarea ref="chapterContent" v-model="chapter.content" rows="10" maxlength="30000" placeholder="编辑讲义正文，学生将以纯文本阅读。"></textarea></label>
              <div class="row">
                <small>{{ chapter.content.length }} / 30000 字</small>
                <div class="actions">
                  <el-button text :disabled="busy || index === 0" @click="move(-1)">上移</el-button>
                  <el-button text :disabled="busy || index === draft.chapters.length - 1" @click="move(1)">下移</el-button>
                  <el-button text type="danger" :disabled="busy" @click="remove">移除本章</el-button>
                </div>
              </div>
            </template>
          </section>
        </section>
      </div>
      <aside class="panel publish">
        <h2>发布范围</h2>
        <p class="hint">只有勾选班级的学生可以阅读和提问。重新发布会替换原来的班级范围。</p>
        <div v-if="classes.length" class="class-list">
          <label v-for="room in classes" :key="room.id" class="check">
            <input v-model="audience" type="checkbox" :value="room.id" />
            <span>{{ room.name }}</span><small>{{ room.member_count }} 人</small>
          </label>
        </div>
        <p v-else>还没有班级。请先保存草稿，再创建班级。</p>
        <RouterLink class="edu-link-pill" to="/teacher/classes">前往班级学情创建班级</RouterLink>
        <p v-if="!audience.length && classes.length" class="hint">发布前请至少选择一个班级。</p>
        <p v-if="!draft.chapters.length" class="hint">发布前请至少添加一章。</p>
        <el-button v-else-if="missingChapter >= 0" text @click="locateChapter">补全第 {{ missingChapter + 1 }} 章标题和正文</el-button>
        <div class="publish-buttons">
          <el-button :disabled="busy || !draft.title.trim()" @click="save">保存草稿</el-button>
          <el-button type="primary" :disabled="busy || !audience.length || !draft.title.trim() || !draft.chapters.length || missingChapter >= 0" @click="publish">
            {{ current?.is_published ? '重新发布' : '发布课程' }}
          </el-button>
          <el-button v-if="current?.is_published" type="danger" text :disabled="busy" @click="withdraw">下架课程</el-button>
        </div>
        <p role="status" class="hint">{{ busy ? '正在处理…' : dirty ? '有尚未保存的修改' : '发布前请核对章节及班级' }}</p>
      </aside>
    </fieldset>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { isAxiosError } from 'axios'
import CourseFilters from '@/components/shared/CourseFilters.vue'
import { coursesApi, type CourseDraft, type CourseSummary, type EditableCourse } from '@/teacher/api/courses'
import { teachingApi, type TeachingClass } from '@/teacher/api/teaching'

const courses = ref<CourseSummary[]>([])
const classes = ref<TeachingClass[]>([])
const editing = ref(false)
const current = ref<EditableCourse>()
const empty = (): CourseDraft => ({ title: '', description: '', chapters: [] })
const draft = ref<CourseDraft>(empty())
const index = ref(0)
const chapter = computed(() => draft.value.chapters[index.value])
const audience = ref<string[]>([])
const busy = ref(false)
const error = ref('')
const picker = ref<HTMLInputElement>()
const titleInput = ref<HTMLInputElement>()
const chapterTitle = ref<HTMLInputElement>()
const chapterContent = ref<HTMLTextAreaElement>()
const importController = ref<AbortController>()
const importProgress = ref<number>()
const retryFile = ref<File>()
const missingChapter = computed(() => draft.value.chapters.findIndex(c => !c.title.trim() || !c.content.trim()))
async function locateChapter() {
  index.value = missingChapter.value
  await nextTick()
  const target = chapter.value?.title.trim() ? chapterContent.value : chapterTitle.value
  target?.focus()
}
const dirty = computed(() => editing.value && JSON.stringify(draft.value) !== JSON.stringify(current.value?.draft ?? empty()))
function status(item: CourseSummary) {
  if (item.is_published) return item.has_changes ? '已发布 · 有新草稿' : '已发布'
  return item.published_at ? '已下架' : '草稿'
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await action() }
  catch (err) {
    const detail = isAxiosError(err) ? err.response?.data?.detail : null
    error.value = typeof detail === 'string' ? detail : '操作失败，请检查课程内容和网络后重试。'
    ElMessage.error(error.value)
  } finally { busy.value = false }
}
async function load() {
  await run(async () => {
    const [list, rooms] = await Promise.all([coursesApi.list(), teachingApi.list()])
    courses.value = list.data.items
    classes.value = rooms.data.items
  })
}
function setCurrent(course?: EditableCourse) {
  current.value = course
  draft.value = course ? JSON.parse(JSON.stringify(course.draft)) : empty()
}
async function open(item?: CourseSummary) {
  await run(async () => {
    const course = item ? (await coursesApi.get(item.id)).data : undefined
    setCurrent(course)
    audience.value = [...(course?.class_ids ?? [])]
    index.value = 0
    retryFile.value = undefined
    editing.value = true
  })
  await nextTick()
  if (!item) titleInput.value?.focus()
}
async function confirm(message: string, action: string) {
  try {
    await ElMessageBox.confirm(message, action, { confirmButtonText: action, cancelButtonText: '取消', type: 'warning' })
    return true
  } catch { return false }
}
async function canLeave() {
  return !busy.value && (!dirty.value || await confirm('尚有未保存的课程内容，离开将丢失本次修改。', '放弃修改'))
}
async function back() {
  if (!(await canLeave())) return
  editing.value = false
  await load()
}
function addChapter() {
  draft.value.chapters.push({ id: crypto.randomUUID(), title: '', content: '' })
  index.value = draft.value.chapters.length - 1
}
function move(step: number) {
  const rows = draft.value.chapters
  const [selected] = rows.splice(index.value, 1)
  index.value += step
  rows.splice(index.value, 0, selected)
}
async function remove() {
  if (!await confirm('从当前草稿移除本章？已发布的版本在重新发布前保持不变。', '移除章节')) return
  draft.value.chapters.splice(index.value, 1)
  index.value = Math.max(0, index.value - 1)
}
async function importFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) await uploadHandout(file)
}
async function uploadHandout(file: File) {
  if (busy.value) return
  await run(async () => {
    retryFile.value = undefined
    if (!file.size || !/\.(pdf|md|markdown)$/i.test(file.name)) {
      error.value = '请选择非空 PDF 或 Markdown 讲义。'
      return
    }
    if (file.size > 10 * 1024 * 1024) { error.value = '单份讲义不能超过 10 MB。'; return }
    if (/\.pdf$/i.test(file.name) && await file.slice(0, 5).text() !== '%PDF-') {
      error.value = '无法读取有效的 PDF 讲义，请重新选择文件。'
      return
    }
    const controller = new AbortController()
    importController.value = controller
    importProgress.value = undefined
    try {
      const { data } = await coursesApi.importFile(file, {
        signal: controller.signal,
        onUploadProgress: ({ progress }) => {
          if (progress !== undefined) importProgress.value = Math.round(progress * 100)
        },
      })
      const rows = draft.value.chapters
      if (!data.chapters.length) { error.value = '未解析出章节，请检查讲义内容。'; return }
      if (rows.length + data.chapters.length > 80 || [...rows, ...data.chapters].reduce((n, c) => n + c.content.length, 0) > 300000) {
        error.value = '导入后将超过 80 章或 30 万字，请拆分讲义。'
        return
      }
      index.value = rows.length
      rows.push(...data.chapters)
      ElMessage.success('已导入 ' + data.chapters.length + ' 个章节，请核对后保存')
    } catch (reason) {
      retryFile.value = file
      if (!controller.signal.aborted) throw reason
      error.value = '已取消导入，现有章节未改变。'
    } finally { importController.value = undefined }
  })
}
async function persist() {
  const response = current.value ? await coursesApi.update(current.value, draft.value) : await coursesApi.create(draft.value)
  setCurrent(response.data)
  return response.data
}
function validLength() {
  if (draft.value.chapters.reduce((total, c) => total + c.content.length, 0) <= 300000) return true
  ElMessage.warning('课程内容不能超过 30 万字，请拆分讲义')
  return false
}
async function save() {
  if (!draft.value.title.trim() || !validLength()) return
  await run(async () => { await persist(); ElMessage.success('草稿已保存') })
}
async function publish() {
  if (!draft.value.title.trim() || !audience.value.length || !draft.value.chapters.length || !validLength()) return
  if (missingChapter.value >= 0) return locateChapter()
  const names = classes.value.filter(c => audience.value.includes(c.id)).map(c => c.name).join('、')
  if (!await confirm('保存并发布《' + draft.value.title + '》到 ' + names + '？未选班级将无法访问。', '确认发布')) return
  await run(async () => {
    const saved = current.value && !dirty.value ? current.value : await persist()
    const { data } = await coursesApi.publish(saved, audience.value)
    setCurrent(data)
    ElMessage.success('课程已发布到指定班级')
  })
}
async function withdraw() {
  if (!current.value || !await confirm('下架后学生将无法访问课程和课程问答。草稿及学习记录会保留。', '确认下架')) return
  await run(async () => {
    current.value = (await coursesApi.withdraw(current.value!)).data
    ElMessage.success('课程已下架')
  })
}
function beforeUnload(event: BeforeUnloadEvent) {
  if (dirty.value) { event.preventDefault(); event.returnValue = '' }
}
onBeforeRouteLeave(canLeave)
onMounted(() => { void load(); window.addEventListener('beforeunload', beforeUnload) })
onBeforeUnmount(() => {
  importController.value?.abort()
  window.removeEventListener('beforeunload', beforeUnload)
})
</script>

<style scoped>
.courses-page { grid-template-columns: minmax(0, 1fr); max-width: 1120px; margin: 0 auto; color: var(--edu-ink); display: grid; gap: 18px; }
.row,.actions { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
.row { justify-content: space-between; }
h1,h2,p { margin: 0; overflow-wrap: anywhere; }
h1 { font-size: 26px; }
h2 { font-size: 18px; }
p,small { color: var(--edu-muted); line-height: 1.65; }
p { margin-top: 6px; font-size: 14px; }
a { color: var(--edu-accent); font-size: 14px; font-weight: 600; }
.panel { padding: clamp(16px, 2vw, 24px); border-radius: 16px; border: 1px solid var(--edu-border); background: var(--edu-surface); min-width: 0; }
.course-grid { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit,minmax(min(300px,100%),1fr)); }
.course { display: grid; gap: 14px; align-content: start; }
.course .actions { padding-top: 14px; border-top: 1px solid var(--edu-border); }
.empty { padding-block: 48px; text-align: center; }
.empty img { width: 58px; margin-bottom: 12px; }
.badge { background: var(--edu-soft); padding: 5px 10px; border-radius: 8px; color: var(--edu-accent); font-size: 13px; }
.badge.live { background: #e4f7ee; color: #146342; }
.failure { color: #b42318; }
.editor { display: grid; grid-template-columns: minmax(0,1fr) minmax(255px,30%); gap: 16px; align-items: start; padding: 0; border: 0; margin: 0; min-width: 0; }
.main-column { display: grid; gap: 16px; min-width: 0; }
label { display: grid; gap: 7px; font-size: 14px; margin-top: 16px; min-width: 0; }
input:not([type=checkbox]),textarea,select { width: 100%; min-width: 0; border: 1px solid var(--edu-border); border-radius: 9px; padding: 10px 12px; font: inherit; color: inherit; background: var(--edu-surface); box-sizing: border-box; }
textarea { resize: vertical; line-height: 1.7; }
input:focus,textarea:focus,select:focus { outline: 2px solid var(--edu-accent); outline-offset: 1px; }
.hint { font-size: 13px; }
.placeholder { padding: 26px 10px; text-align: center; background: var(--edu-soft); border-radius: 10px; margin-top: 14px; }
.class-list { margin-block: 14px; display: grid; max-height: 36vh; overflow-y: auto; }
.check { display: flex; align-items: center; gap: 10px; margin: 0; padding: 12px 4px; border-bottom: 1px solid var(--edu-border); cursor: pointer; }
.check input { width: 17px; height: 17px; accent-color: var(--edu-accent); }
.check span { flex: 1; overflow-wrap: anywhere; }
.publish-buttons { display: grid; gap: 10px; margin-top: 20px; }
.editor .el-button { margin: 0; }
.publish { position: sticky; top: 14px; }
@media (max-width: 780px) { .editor { grid-template-columns: minmax(0,1fr); } .publish { position: static; } }
</style>
