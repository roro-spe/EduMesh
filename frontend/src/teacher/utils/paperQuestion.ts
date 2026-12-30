import type { PaperQuestion, QuestionType } from '@/api/exam'

export const choiceLetters = 'ABCDEFGH'
// A leading tab distinguishes literal option-like lines written by the editor.
const optionLine = /^[ \u3000]*([A-Ha-hＡ-Ｈａ-ｈ])(?:[.．、)）:：][ \u3000]?|[ \u3000]+)(.*)$/u

export function isChoice(type: QuestionType) {
  return type === 'single_choice' || type === 'multi_choice'
}

export function parseChoice(content: string) {
  const prompt: string[] = []
  const options: string[] = []
  for (const line of content.split(/\r?\n/)) {
    const match = optionLine.exec(line)
    const literal = line.startsWith('\t') && (line[1] === '\t' || optionLine.test(line.slice(1))) ? line.slice(1) : line
    if (match && match[1].normalize('NFKC').toUpperCase() === choiceLetters[options.length]) {
      options.push(match[2])
    } else if (options.length) {
      options[options.length - 1] += '\n' + literal
    } else {
      prompt.push(literal)
    }
  }
  return options.length >= 2 ? { prompt: prompt.join('\n'), options } : null
}

export function formatChoice(prompt: string, options: string[]) {
  function escapeLiteralLine(line: string) {
    return optionLine.test(line) || line.startsWith('\t') ? '\t' + line : line
  }
  const promptLines = prompt.split(/\r?\n/).map(escapeLiteralLine)
  const optionLines = options.flatMap((option, index) => {
    const [first, ...rest] = option.split(/\r?\n/)
    return [`${choiceLetters[index]}. ${first}`, ...rest.map(escapeLiteralLine)]
  })
  return [...promptLines, ...optionLines].join('\n')
}

export function choiceAnswerLetters(answer: string) {
  return [...answer.trim().normalize('NFKC').toUpperCase()]
}

export function normalizeChoiceAnswer(answer: string) {
  const letters = choiceAnswerLetters(answer)
  return letters.every(letter => choiceLetters.includes(letter)) ? letters.join('') : answer
}

export function paperQuestionError(question: PaperQuestion, draft = false) {
  if (!question.content.trim()) return '请填写题干'
  if (question.content.length > 5000) return '题干和选项合计最多 5000 字'
  if (question.score == null || !Number.isInteger(question.score) || question.score < 1 || question.score > 100) return '请填写 1 至 100 的整数分值'
  const answer = question.correct_answer.trim()
  if (isChoice(question.question_type)) {
    const choice = parseChoice(question.content)
    if (!choice?.prompt.trim()) return '请填写题干，并录入至少两个选项'
    if (choice.options.some(option => !option.trim())) return '请填写每个选项的内容，或移除空选项'
    if (draft && !answer) return ''
    const selected = choiceAnswerLetters(answer)
    if (question.question_type === 'single_choice' ? selected.length !== 1 : selected.length < 2) {
      return question.question_type === 'single_choice' ? '请选择一个正确答案' : '请选择至少两个正确答案'
    }
    const validLetters = choiceLetters.slice(0, choice.options.length)
    if (new Set(selected).size !== selected.length || selected.some(letter => !validLetters.includes(letter))) return '正确答案必须对应当前选项'
    return ''
  }
  if (draft && !answer) return ''
  if (question.question_type === 'judge') {
    if (!['正确', '错误'].includes(answer)) return '请选择正确或错误'
  } else if (!answer) {
    return question.question_type === 'code' ? '请填写参考实现与判分要点' : '请填写参考答案与评分要点'
  }
  return ''
}
