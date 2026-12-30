<template>
  <div class="pipeline-card">
    <!-- 标题栏 -->
    <div class="pipeline-header">
      <el-icon class="pipeline-icon"><MagicStick /></el-icon>
      <span class="pipeline-title">{{ title }}</span>
    </div>

    <!-- 简介 -->
    <p class="pipeline-intro">{{ intro }}</p>

    <!-- 步骤列表 -->
    <div class="pipeline-steps">
      <div
        v-for="(step, index) in steps"
        :key="step.step"
        class="step-wrapper"
      >
        <!-- 步骤卡片 -->
        <div class="step-card">
          <div class="step-left">
            <div class="step-badge" :class="`step-badge--${step.agent_type}`">
              <img :src="agentIcon[step.agent_type] ?? courseIcon" alt="" />
            </div>
            <div class="step-info">
              <div class="step-label">
                <span class="step-num">第 {{ step.step }} 步</span>
                <span class="step-name">{{ step.label }}</span>
              </div>
              <div class="step-desc">{{ step.desc }}</div>
              <div v-if="step.tip" class="step-tip">
                <el-icon><InfoFilled /></el-icon>
                {{ step.tip }}
              </div>
            </div>
          </div>
          <el-button
            type="primary"
            :plain="step.step > 1"
            size="small"
            class="step-btn"
            @click="router.push(step.action_url)"
          >
            {{ step.action_label }} →
          </el-button>
        </div>

        <!-- 步骤间箭头（最后一步不显示） -->
        <div v-if="index < steps.length - 1" class="step-arrow">
          <el-icon><ArrowDown /></el-icon>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { MagicStick, InfoFilled, ArrowDown } from '@element-plus/icons-vue'
import resumeIcon from '@/assets/tool-resume.svg'
import interviewIcon from '@/assets/tool-interview.svg'
import examIcon from '@/assets/tool-exam.svg'
import courseIcon from '@/assets/tool-course.svg'

defineProps<{
  title: string
  intro: string
  steps: Array<{
    step: number
    agent_type: string
    label: string
    desc: string
    action_label: string
    action_url: string
    tip: string
  }>
}>()

const router = useRouter()

const agentIcon: Record<string, string> = {
  resume: resumeIcon,
  interview: interviewIcon,
  exam: examIcon,
  qa: courseIcon,
}
</script>

<style scoped>
.pipeline-card {
  background: #fff;
  border: 1px solid #d8e3fa;
  border-radius: 16px;
  overflow: hidden;
  margin: 14px 0 4px;
  font-size: 13px;
}

.pipeline-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 17px 20px;
  font-weight: 600;
  color: #345cde;
  background: linear-gradient(100deg, #ebf4ff, #e4e9ff, #e4f5ff);
}

.pipeline-icon {
  font-size: 15px;
}

.pipeline-title {
  flex: 1;
  font-size: 14px;
}

.pipeline-tag {
  font-size: 11px;
}

.pipeline-intro {
  margin: 14px 20px 0;
  color: #595959;
  line-height: 1.6;
  font-size: 12.5px;
}

.pipeline-steps {
  display: flex;
  flex-direction: column;
  padding: 0 20px 12px;
}

.step-wrapper {
  display: flex;
  flex-direction: column;
  align-items: stretch;
}

.step-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: #fff;
  border: 0;
  border-radius: 0;
  padding: 16px 0;
  gap: 12px;
}

.step-left {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  flex: 1;
}

.step-badge {
  width: 48px;
  height: 48px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
  flex-shrink: 0;
  background: #fff7e6;
}

.step-badge--resume    { background: #e6f4ff; }
.step-badge--interview { background: #fff0f6; }
.step-badge--exam      { background: #f6ffed; }
.step-badge--qa        { background: #f0f7ff; }
.step-badge img { width: 100%; height: 100%; object-fit: contain; }

.step-info {
  display: flex;
  flex-direction: column;
  gap: 3px;
  flex: 1;
}

.step-label {
  display: flex;
  align-items: center;
  gap: 6px;
}

.step-num {
  font-size: 11px;
  color: #8c8c8c;
  background: #f5f5f5;
  padding: 1px 5px;
  border-radius: 3px;
}

.step-name {
  font-weight: 600;
  color: #12254b;
  font-size: 16px;
}

.step-desc {
  color: #595959;
  font-size: 12px;
  line-height: 1.5;
}

.step-tip {
  display: flex;
  align-items: center;
  gap: 4px;
  color: #d46b08;
  font-size: 11.5px;
}

.step-btn {
  flex-shrink: 0;
}

.step-arrow { height: 1px; background: #e0e8f7; }
.step-arrow .el-icon { display: none; }
@media (max-width: 620px) {
  .step-card { align-items: center; flex-wrap: wrap; }
  .step-left { min-width: 0; }
  .step-label { flex-wrap: wrap; }
  .step-info, .step-desc, .step-tip { overflow-wrap: anywhere; }
  .step-btn { min-height: 44px; }
}
</style>
