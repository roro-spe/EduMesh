<template>
  <AssistantChat assistant-intro="学习问答、个人成绩与求职复盘" empty-intro="可以从这些问题开始。"
    composer-label="输入需求" composer-placeholder="描述你想完成的任务" shortcuts-label="学习与求职任务"
    :examples="examples" :course-field="CourseScopeSelect" :course-label="courseName">
    <template #help>
      <p>助手可查询你自己的已发布成绩和已完成报告，也能按失分知识点生成复习计划。</p>
    </template>
    <template #workflow="{ workflow }">
      <AssistantWorkflowCard :workflow="workflow" />
    </template>
  </AssistantChat>
</template>

<script setup lang="ts">
import AssistantChat from '@/components/chat/AssistantChat.vue'
import { courseName } from '@/utils/courseNames'
import CourseScopeSelect from '../components/CourseScopeSelect.vue'
import AssistantWorkflowCard from '../components/AssistantWorkflowCard.vue'

const examples = ['查询我的最近考试成绩', '分析我的错题', '生成一周复习计划', '查看我的简历报告', '复盘我的模拟面试', '解释一下 Python 的 GIL']
</script>
