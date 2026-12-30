<template>
  <div class="chat-bubble" :class="role">
    <div class="avatar" aria-hidden="true">
      <img v-if="role === 'assistant'" :src="tutor" alt="" />
      <span v-else class="user-avatar">我</span>
    </div>
    <div class="bubble-body">
      <div v-if="role === 'assistant'" class="assistant-name">{{ assistantName || 'AI 学习助手' }}</div>
      <div class="bubble-content">
        <slot />
      </div>
      <div v-if="role === 'assistant' && visibleSources.length" class="sources">
        <details>
          <summary>参考来源 · {{ visibleSources.length }}</summary>
            <ul>
              <li v-for="(src, i) in visibleSources" :key="i">
                <a v-if="isWebLink(src)" :href="src" target="_blank" rel="noopener noreferrer">{{ src }}</a>
                <span v-else>{{ src }}</span>
              </li>
            </ul>
        </details>
      </div>
      <div v-if="role === 'assistant' && citations?.length" class="sources">
        <details>
          <summary>课程原文引用 · {{ citations.length }}</summary>
          <ul>
            <li v-for="(citation, index) in citations" :key="citation.course_id + citation.chapter_id + index">
              <RouterLink :to="{ name: 'courses', query: { course_id: citation.course_id, chapter_id: citation.chapter_id },
                state: { courseCitation: { courseId: citation.course_id, chapterId: citation.chapter_id, quote: citation.quote || '' } } }">
                {{ citation.title ? '查看原文 · ' + citation.title : '查看原文' }}
              </RouterLink>
              <blockquote v-if="citation.quote">{{ citation.quote }}</blockquote>
            </li>
          </ul>
        </details>
      </div>
      <div v-if="$slots.actions" class="bubble-actions"><slot name="actions" /></div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import tutor from '@/assets/ai-tutor.svg'
const props = defineProps<{
  role: 'user' | 'assistant'
  sources?: string[]
  citations?: Array<{ course_id: string; chapter_id: string; title: string; quote?: string }>
  assistantName?: string
}>()
function isWebLink(source: string) {
  return /^https?:\/\//i.test(source)
}
const visibleSources = computed(() => props.citations?.length
  ? (props.sources ?? []).filter(isWebLink)
  : props.sources ?? [])
</script>

<style scoped>
.chat-bubble {
  display: flex;
  gap: 10px;
  margin-bottom: 16px;
}
.chat-bubble.user {
  flex-direction: row-reverse;
}
.avatar {
  font-size: 24px;
  flex-shrink: 0;
  width: 48px;
  height: 48px;
  display: flex;
  align-items: center;
  justify-content: center;
}
.avatar img { width: 100%; height: 100%; object-fit: contain; }
.user-avatar { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; background: #dce6ff; color: #345cde; font-size: 14px; font-weight: 700; }
.bubble-body {
  max-width: min(86%, 880px);
  min-width: 0;
}
.assistant .bubble-body { flex: 1; max-width: min(calc(100% - 58px), 880px); }
.assistant-name { margin: 7px 0 10px; color: #12254b; font-size: 16px; font-weight: 700; }
.bubble-content {
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 14px;
  line-height: 1.75;
  word-break: break-word;
}
.user .bubble-content {
  background: var(--chat-user-bg, #345cde);
  color: #fff;
  border-bottom-right-radius: 4px;
}
.assistant .bubble-content {
  padding: 0;
  background: transparent;
}
.sources {
  margin-top: 10px;
  font-size: 12px;
}
.sources details { border-top: 1px solid var(--edu-border); }
.sources summary { display: list-item; padding: 12px 2px; min-height: 44px; color: var(--edu-accent); font-weight: 650; cursor: pointer; }
.sources ul {
  margin: 0;
  padding-left: 16px;
  color: #595959;
}
.sources li { margin-bottom: 4px; overflow-wrap: anywhere; }
.sources blockquote { margin: 4px 0 10px; padding-left: 10px; border-left: 2px solid var(--edu-border); white-space: pre-wrap; }
.sources a { color: var(--edu-accent); }
.bubble-actions { margin-top: 4px; }
@media (max-width: 520px) {
  .chat-bubble { gap: 5px; }
  .avatar { width: 36px; height: 36px; font-size: 17px; }
  .chat-bubble.assistant { display: grid; grid-template-columns: 36px minmax(0, 1fr); column-gap: 8px; }
  .assistant .bubble-body { display: contents; }
  .assistant .assistant-name { grid-column: 2; grid-row: 1; align-self: center; margin: 0; }
  .assistant .bubble-content, .assistant .sources, .assistant .bubble-actions { grid-column: 1 / -1; min-width: 0; }
}
</style>
