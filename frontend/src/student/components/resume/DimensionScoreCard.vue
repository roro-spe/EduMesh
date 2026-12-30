<template>
  <el-card ref="cardEl" class="dimension-card">
    <div class="dim-header">
      <div class="dim-title">
        <span class="dim-name">{{ dimension }}</span>
        <span class="dim-weight">权重 {{ weight != null ? (weight * 100).toFixed(0) + '%' : '暂无' }}</span>
      </div>
      <div class="dim-score">
        <span class="score-val">{{ score ?? '暂无评分' }}</span>
        <span v-if="score != null" class="score-max">/100</span>
      </div>
    </div>
    <el-progress v-if="score != null"
      :percentage="score"
      :color="progressColor"
      :stroke-width="8"
      :show-text="false"
      style="margin: 8px 0 10px"
    />

    <div v-if="allIssues.length || allSuggestions.length" :id="listsId" class="dim-lists">
      <div v-if="visibleIssues.length" class="list-block">
        <div class="list-heading">需关注的问题</div>
        <div v-for="(issue, i) in visibleIssues" :key="i" class="issue-item">
          <el-icon color="#b42318" class="item-icon"><Warning /></el-icon>
          <span>{{ issue }}</span>
        </div>
      </div>

      <div v-if="visibleSuggestions.length" class="list-block">
        <div class="list-heading">改进建议</div>
        <div v-for="(s, i) in visibleSuggestions" :key="i" class="suggestion-item">
          <el-icon color="#137360" class="item-icon"><CircleCheck /></el-icon>
          <span>{{ s }}</span>
        </div>
      </div>
    </div>

    <button v-if="hiddenCount > 0" type="button" class="toggle-more" :aria-expanded="expanded" :aria-controls="listsId" @click="toggle">
      {{ expanded ? '收起' : `展开其余 ${hiddenCount} 条` }}
    </button>
  </el-card>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { Warning, CircleCheck } from '@element-plus/icons-vue'

const DEFAULT_VISIBLE = 2
const props = defineProps<{
  dimension: string
  score: number | null
  weight: number | null
  issues: string[]
  suggestions: string[]
  openByDefault?: boolean
}>()

const expanded = ref(Boolean(props.openByDefault))
const cardEl = ref<{ $el?: HTMLElement } | null>(null)
const listsId = `dim-lists-${Math.random().toString(36).slice(2, 8)}`
const allIssues = computed(() => props.issues ?? [])
const allSuggestions = computed(() => props.suggestions ?? [])
const visibleIssues = computed(() => expanded.value ? allIssues.value : allIssues.value.slice(0, DEFAULT_VISIBLE))
const visibleSuggestions = computed(() => expanded.value ? allSuggestions.value : allSuggestions.value.slice(0, DEFAULT_VISIBLE))
const hiddenCount = computed(() =>
  Math.max(0, allIssues.value.length - DEFAULT_VISIBLE) + Math.max(0, allSuggestions.value.length - DEFAULT_VISIBLE),
)

const progressColor = computed(() => {
  if (props.score != null && props.score >= 80) return '#137360'
  if (props.score != null && props.score >= 60) return '#a66000'
  return '#b42318'
})

function findScrollParent(el: HTMLElement): HTMLElement | Window {
  let node: HTMLElement | null = el.parentElement
  while (node) {
    const style = getComputedStyle(node)
    if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 1) return node
    node = node.parentElement
  }
  return window
}

function keepCardInView() {
  nextTick(() => {
    const el = cardEl.value?.$el
    if (!el) return
    const scroller = findScrollParent(el)
    const rect = el.getBoundingClientRect()
    const margin = 12
    if (scroller === window) {
      if (rect.top < margin) window.scrollBy(0, rect.top - margin)
      else if (rect.bottom > window.innerHeight - margin) window.scrollBy(0, rect.bottom - (window.innerHeight - margin))
      return
    }
    const container = scroller as HTMLElement
    const view = container.getBoundingClientRect()
    const viewTop = view.top + margin
    const viewBottom = view.bottom - margin
    if (rect.top < viewTop) {
      // 收起或卡片顶部被遮挡：把当前卡片顶部带回视口内，而不是让页面跳到下一张卡
      container.scrollTop -= viewTop - rect.top
    } else if (rect.bottom > viewBottom) {
      // 展开后尽量露出卡片底部；卡片高于视口时优先保持顶部与操作按钮可见
      container.scrollTop += Math.min(rect.bottom - viewBottom, Math.max(0, rect.top - viewTop))
    }
  })
}

function toggle() {
  expanded.value = !expanded.value
  keepCardInView()
}
</script>

<style scoped>
.dimension-card { width: 100%; }
.dimension-card :deep(.el-card__body) { padding: 18px 22px; }
.dim-header { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.dim-title { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; min-width: 0; }
.dim-name { font-weight: 600; font-size: 16px; color: var(--edu-ink); }
.dim-weight { font-size: 13px; color: var(--edu-muted); }
.dim-score { display: flex; align-items: baseline; gap: 2px; flex: none; }
.score-val { font-size: 22px; font-weight: 700; color: var(--edu-accent); }
.score-max { font-size: 13px; color: var(--edu-muted); }
.dim-lists { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 28px; margin-top: 10px; }
.list-block:only-child { grid-column: 1 / -1; }
.list-heading { margin-bottom: 6px; font-size: 13px; font-weight: 650; color: var(--edu-ink); }
.issue-item, .suggestion-item { display: flex; align-items: flex-start; gap: 7px; font-size: 13.5px; line-height: 1.65; margin-bottom: 6px; overflow-wrap: anywhere; }
.item-icon { flex: none; margin-top: 3px; font-size: 14px; }
.toggle-more { margin-top: 4px; min-height: 44px; padding: 4px 2px; border: 0; background: transparent; color: var(--edu-accent); font-size: 13px; font-weight: 600; cursor: pointer; }
.toggle-more:hover { text-decoration: underline; text-underline-offset: 3px; }
@media (max-width: 767px) {
  .dimension-card :deep(.el-card__body) { padding: 16px; }
  .dim-lists { grid-template-columns: minmax(0, 1fr); }
}
</style>
