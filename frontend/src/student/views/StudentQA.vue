<template>
  <QAChatView :course-field="CourseScopeSelect" course-help="选择课程后优先检索对应讲义。" course-action="选择"
    draft-hint="也可在上方选择课程后再发送。" composer-placeholder="输入课程问题">
    <template #workflow="{ workflow }">
      <AssistantWorkflowCard :workflow="workflow" />
    </template>
  </QAChatView>
</template>

<script setup lang="ts">
import QAChatView from '@/shared/views/QAChatView.vue'
import CourseScopeSelect from '../components/CourseScopeSelect.vue'
import AssistantWorkflowCard from '../components/AssistantWorkflowCard.vue'
</script>
