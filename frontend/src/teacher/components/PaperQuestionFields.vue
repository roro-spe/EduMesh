<template>
  <div v-if="choice" class="choice-fields">
    <label>题干 <textarea :value="choice.prompt" maxlength="5000" rows="3"
      @input="rewrite(($event.target as HTMLTextAreaElement).value, choice.options)" /></label>
    <fieldset class="option-editor">
      <legend>选项与正确答案</legend>
      <p>{{ question.question_type === 'single_choice' ? '标记一个正确选项。' : '标记至少两个正确选项。' }}</p>
      <div v-for="(option, index) in choice.options" :key="index" class="option-row">
        <label>
          选项 {{ choiceLetters[index] }}
          <textarea :value="option" maxlength="5000" rows="2" @input="setOption(index, ($event.target as HTMLTextAreaElement).value)" />
        </label>
        <div class="option-actions">
          <label class="correct-option">
            <input :type="question.question_type === 'single_choice' ? 'radio' : 'checkbox'"
              :name="`correct-option-${number}`" :checked="answerLetters.includes(choiceLetters[index])"
              :aria-label="`选项 ${choiceLetters[index]} 为正确答案`" @change="selectAnswer(choiceLetters[index], ($event.target as HTMLInputElement).checked)" />
            正确答案
          </label>
          <button v-if="choice.options.length > 2" type="button" class="edu-link-pill"
            :aria-label="`移除选项 ${choiceLetters[index]}`" @click="removeOption(index)">移除</button>
        </div>
      </div>
      <button v-if="choice.options.length < choiceLetters.length" type="button" class="edu-link-pill" @click="rewrite(choice.prompt, [...choice.options, ''])">添加选项</button>
    </fieldset>
  </div>
  <template v-else>
    <label>{{ isChoice(question.question_type) ? '题干与选项' : '题干' }}
      <textarea v-model="question.content" maxlength="5000" rows="4" />
    </label>
    <template v-if="isChoice(question.question_type)">
      <p>选项需分行，以 A.、B. 等连续字母开头。整理选项行后即可选择正确答案。</p>
      <label>已有参考答案
        <input v-model="question.correct_answer" maxlength="8" @input="question.answer_source = null" />
      </label>
      <button v-if="!readOnly" type="button" class="edu-link-pill" @click="rewrite(question.content, ['', ''])">添加结构化选项</button>
    </template>
    <label v-else-if="question.question_type === 'judge'">正确答案
      <select :value="question.correct_answer" @change="updateAnswer(($event.target as HTMLSelectElement).value)">
        <option value="">请选择</option><option value="正确">正确</option><option value="错误">错误</option>
      </select>
    </label>
    <label v-else>{{ question.question_type === 'code' ? '参考实现与判分要点' : '参考答案与评分要点' }}
      <textarea v-model="question.correct_answer" maxlength="5000" rows="3" @input="question.answer_source = null" />
    </label>
  </template>
  <p v-if="question.answer_source === 'model'">本地模型生成，请核对参考答案。</p>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { PaperQuestion } from '@/api/exam'
import { choiceAnswerLetters, choiceLetters, formatChoice, isChoice, parseChoice } from '@/teacher/utils/paperQuestion'

const props = defineProps<{ question: PaperQuestion; number: number; readOnly: boolean }>()
const choice = computed(() => isChoice(props.question.question_type) ? parseChoice(props.question.content) : null)
const answerLetters = computed(() => choiceAnswerLetters(props.question.correct_answer))

function rewrite(prompt: string, options: string[]) {
  props.question.content = formatChoice(prompt, options)
}

function setOption(index: number, value: string) {
  if (!choice.value) return
  const options = [...choice.value.options]
  options[index] = value
  rewrite(choice.value.prompt, options)
}

function updateAnswer(value: string) {
  props.question.correct_answer = value
  props.question.answer_source = null
}

function selectAnswer(letter: string, checked: boolean) {
  if (props.question.question_type === 'single_choice') {
    updateAnswer(letter)
    return
  }
  const selected = new Set(answerLetters.value)
  if (checked) selected.add(letter)
  else selected.delete(letter)
  updateAnswer([...selected].sort().join(''))
}

function removeOption(index: number) {
  if (!choice.value || choice.value.options.length <= 2) return
  const originalCount = choice.value.options.length
  const options = choice.value.options.filter((_, current) => current !== index)
  const answer = answerLetters.value.flatMap(letter => {
    const original = choiceLetters.indexOf(letter)
    if (original === -1 || original === index || original >= originalCount) return []
    return [choiceLetters[original > index ? original - 1 : original]]
  }).join('')
  rewrite(choice.value.prompt, options)
  updateAnswer(answer)
}
</script>

<style scoped>
label { display: grid; gap: 6px; margin-bottom: 10px; font-size: 14px; }
textarea, input:not([type=radio]):not([type=checkbox]), select { box-sizing: border-box; width: 100%; min-width: 0; min-height: 44px; padding: 8px 10px; border: 1px solid var(--el-border-color); border-radius: var(--edu-radius-sm); color: inherit; background: var(--edu-surface); font: inherit; }
textarea { resize: vertical; line-height: 1.6; }
textarea:focus-visible, input:focus-visible, select:focus-visible { outline: 2px solid var(--edu-accent); outline-offset: 2px; }
input[type=radio], input[type=checkbox] { accent-color: var(--edu-accent); }
.option-editor { margin-block: 8px; padding: 12px; border: 1px solid var(--edu-border); border-radius: 8px; }
.option-editor p { margin: 0 0 8px; }
.option-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; align-items: center; }
.option-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.option-actions .correct-option { display: inline-flex; align-items: center; gap: 6px; min-height: 44px; margin: 0; }
@media (max-width: 600px) {
  .option-row { grid-template-columns: minmax(0, 1fr); margin-bottom: 10px; gap: 0; }
}
</style>
