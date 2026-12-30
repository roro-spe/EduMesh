<template>
  <AssistantChat assistant-intro="教学问答、学情分析与备课草稿" empty-intro="可以从这些教学相关问题开始。"
    composer-label="输入教学问题" composer-placeholder="输入课程知识问题或需要梳理的内容" shortcuts-label="教学任务与草稿"
    :examples="examples" :course-field="CourseIdInput">
    <template #help>
      <p>学情分析汇总当前教学空间的已发布成绩。可输入「考试学情分析：试卷名称」指定试卷。教案与试卷以可复制的草稿交付。</p>
      <p>
        请在「教学任务」中办理
        <RouterLink to="/teacher/exams">试卷管理</RouterLink>、
        <RouterLink :to="{ path: '/teacher/exam-review', query: { share: '1' } }">试卷分享</RouterLink>、
        <RouterLink to="/teacher/exam-review">复核与发布成绩</RouterLink>及
        <RouterLink to="/teacher/knowledge-pending">知识补充</RouterLink>。
      </p>
    </template>
    <template #actions="{ message }">
      <button v-if="!message.partial && message.meta?.paper_turn_id" type="button" class="copy-answer"
        :disabled="Boolean(savingPaper)" @click="savePaperDraft(message.meta.paper_turn_id)">
        {{ savingPaper === message.meta.paper_turn_id ? '正在保存…' : '保存为试卷草稿' }}
      </button>
    </template>
  </AssistantChat>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import AssistantChat from '@/components/chat/AssistantChat.vue'
import { useAuthStore } from '@/stores/auth'
import { examApi } from '../api/exam'
import CourseIdInput from '../components/CourseIdInput.vue'

const examples = ['考试学情分析', '查看待复核答卷', '查看待补充问题', '生成教案草稿：Java 集合', '生成试卷草稿：数据库基础', '如何向学生讲清楚 Python 装饰器']
const auth = useAuthStore()
const router = useRouter()
const savingPaper = ref('')

async function savePaperDraft(turnId: string) {
  if (!auth.isTeacher || savingPaper.value) return
  savingPaper.value = turnId
  try {
    const { data } = await examApi.saveChatPaper(turnId)
    await router.push({ name: 'teacher-exams', query: { paper: data.id } })
  } catch {
    ElMessage.error('试卷草稿未能打开，可重试保存。')
  } finally {
    savingPaper.value = ''
  }
}
</script>
