<template>
  <section class="join-class" aria-labelledby="join-class-heading">
    <h1 id="join-class-heading">班级邀请</h1>
    <p v-if="loading" role="status">正在读取班级邀请…</p>
    <div v-else-if="failed" role="alert">
      <p>无法打开邀请，请确认使用同一教学空间的学生账号。</p>
      <el-button @click="load">重试</el-button>
    </div>
    <template v-else-if="invite">
      <h2>{{ invite.name }}</h2>
      <p>课程：{{ inviteCourseLabels }}</p>
      <p v-if="!invite.joined">加入后，任课教师可以查看你在本班课程的章节进度、班级试卷提交状态和补学复测结果。</p>
      <p v-else role="status">你已加入此班级。</p>
      <el-button v-if="!invite.joined" type="primary" :loading="joining" @click="join">确认加入班级</el-button>
      <RouterLink v-else :to="{ name: 'courses' }">前往课程目录</RouterLink>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { invitationApi, type ClassInvitation } from '@/student/api/invitations'
import { courseName } from '@/utils/courseNames'

const route = useRoute()
const invite = ref<ClassInvitation>()
const inviteCourseLabels = computed(() => {
  const current = invite.value
  if (!current) return ''
  const ids = current.course_ids?.length ? current.course_ids : (current.course_id ? [current.course_id] : [])
  if (!ids.length) return '暂未发布课程'
  return ids.map(id => current.course_titles?.[id] || courseName(id)).join('、')
})
const loading = ref(false)
const failed = ref(false)
const joining = ref(false)
let latestRequest = 0

async function load() {
  const request = ++latestRequest
  loading.value = true
  failed.value = false
  invite.value = undefined
  try {
    const { data } = await invitationApi.invitation(String(route.params.classId))
    if (request === latestRequest) invite.value = data
  } catch {
    if (request === latestRequest) failed.value = true
  } finally {
    if (request === latestRequest) loading.value = false
  }
}

async function join() {
  const id = invite.value?.id
  if (!id || joining.value) return
  joining.value = true
  try {
    const { data } = await invitationApi.join(id)
    if (invite.value?.id === id) invite.value = data
  } catch {
    ElMessage.error('加入失败，请刷新邀请后重试')
  } finally {
    joining.value = false
  }
}

watch(() => route.params.classId, load, { immediate: true })
</script>

<style scoped>
.join-class { max-width: 620px; margin: 12px auto; padding: 24px; border: 1px solid var(--edu-border); border-radius: 14px; background: var(--edu-surface); }
h1, h2 { margin: 0 0 12px; }
h2 { font-size: 19px; }
p { color: var(--edu-muted); line-height: 1.65; }
a { color: var(--edu-accent); }
</style>
