<template>
  <label :for="id">课程 ID</label>
  <el-input :id="id" v-model="course" maxlength="64" placeholder="留空使用通用问答" :disabled="disabled" />
</template>

<script setup lang="ts">
defineProps<{ id: string; disabled?: boolean }>()
const course = defineModel<string>({ required: true })
</script>
