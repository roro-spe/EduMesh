<template>
  <div class="md-content">
    <div v-html="rendered" @click="copyCode" />
    <span v-if="copyStatus" class="code-copy-status" role="status">{{ copyStatus }}</span>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import MarkdownIt from 'markdown-it'
import hljs from 'highlight.js/lib/common'
import 'highlight.js/styles/github.css'
import { copyChatText } from './copyChatText'

const props = defineProps<{ content: string; showCodeTools?: boolean; copyable?: boolean }>()
const copyStatus = ref('')

const md = new MarkdownIt({
  html: false,
  linkify: true,
  typographer: true,
  highlight(str: string, lang: string): string {
    if (lang && hljs.getLanguage(lang)) {
      try {
        return (
          '<pre class="hljs"><code>' +
          hljs.highlight(str, { language: lang, ignoreIllegals: true }).value +
          '</code></pre>'
        )
      } catch { /* ignore */ }
    }
    return '<pre class="hljs"><code>' + md.utils.escapeHtml(str) + '</code></pre>'
  },
})

const renderFence = md.renderer.rules.fence!
md.renderer.rules.fence = (tokens, index, options, env, renderer) => {
  const block = renderFence(tokens, index, options, env, renderer)
  if (!env.showCodeTools) return block
  const language = md.utils.escapeHtml(tokens[index].info.trim().split(/\s+/, 1)[0] || '纯文本')
  const copyButton = env.copyable ? '<button class="copy-code" type="button">复制代码</button>' : ''
  return `<div class="code-block"><div class="code-header"><span>${language}</span>${copyButton}</div>${block}</div>`
}
const rendered = computed(() => md.render(props.content, { showCodeTools: props.showCodeTools, copyable: props.copyable }))

async function copyCode(event: MouseEvent) {
  if (!props.copyable || !(event.target instanceof Element)) return
  const button = event.target.closest('button.copy-code')
  const code = button?.closest('.code-block')?.querySelector('pre code')?.textContent
  if (code === undefined || code === null) return
  try {
    await copyChatText(code)
    copyStatus.value = '代码已复制'
  } catch {
    copyStatus.value = '复制失败，可选中文本手动复制'
  }
}
</script>

<style scoped>
.md-content :deep(p) { margin: 0 0 10px; }
.md-content :deep(p:last-child) { margin-bottom: 0; }
.md-content :deep(pre.hljs) {
  border-radius: 6px;
  padding: 12px;
  overflow-x: auto;
  font-size: 13px;
  margin: 8px 0;
}
.md-content :deep(code:not(pre code)) {
  background: #f5f5f5;
  padding: 1px 5px;
  border-radius: 3px;
  font-size: 13px;
}
.md-content :deep(ul), .md-content :deep(ol) {
  padding-left: 20px;
  margin: 4px 0;
}
.md-content { min-width: 0; overflow-wrap: anywhere; }
.md-content :deep(h1), .md-content :deep(h2), .md-content :deep(h3) { margin: 14px 0 6px; line-height: 1.35; }
.md-content :deep(h1) { font-size: 1.35em; }
.md-content :deep(h2) { font-size: 1.2em; }
.md-content :deep(h3) { font-size: 1.1em; }
.md-content :deep(blockquote) { margin: 8px 0; padding: 5px 10px; border-inline-start: 3px solid var(--edu-border); color: var(--edu-muted); }
.md-content :deep(img) { max-width: 100%; height: auto; }
.md-content :deep(.code-block) { margin: 10px 0; overflow: hidden; border: 1px solid var(--edu-border); border-radius: 10px; }
.md-content :deep(.code-block pre) { margin: 0; border-radius: 0; overflow-wrap: normal; word-break: normal; }
.md-content :deep(.code-header) { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 0 10px; min-height: 36px; background: var(--edu-soft); color: var(--edu-muted); font-size: 12px; }
.md-content :deep(.code-header span) { min-width: 0; overflow-wrap: anywhere; }
.md-content :deep(.copy-code) { flex: none; padding: 0 4px; min-height: 44px; border: 0; color: var(--edu-accent); background: transparent; cursor: pointer; }
.code-copy-status { color: var(--edu-muted); font-size: 12px; }
.md-content :deep(table) { display: block; max-width: 100%; overflow-x: auto; border-collapse: collapse; }
.md-content :deep(th), .md-content :deep(td) { border: 1px solid #dce5f4; padding: 6px 9px; }
</style>
