<template>
  <QAChatView :course-field="CourseIdInput" course-help="填写课程 ID 后优先检索对应资料。" course-action="查看"
    course-hint="填写课程 ID 以检索对应课程资料。" draft-hint="可在上方填写课程 ID 后再发送。"
    composer-placeholder="输入课程知识或资料相关问题">
    <template #help>
      <p>待补充问题可前往 <RouterLink to="/teacher/knowledge-pending">知识补充</RouterLink>。</p>
    </template>
  </QAChatView>
</template>

<script setup lang="ts">
import QAChatView from '@/shared/views/QAChatView.vue'
import CourseIdInput from '../components/CourseIdInput.vue'
</script>
