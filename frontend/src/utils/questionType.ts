const QUESTION_TYPE_LABELS: Record<string, string> = {
  single_choice: '单选',
  multi_choice: '多选',
  judge: '判断',
  short_answer: '简答',
  code: '代码',
}

/** 把后端题型枚举转为学生/教师可读的中文名称；未知值原样显示。 */
export function questionTypeLabel(type?: string | null): string {
  const key = (type ?? '').trim()
  if (!key) return '未知题型'
  return QUESTION_TYPE_LABELS[key] ?? key
}
