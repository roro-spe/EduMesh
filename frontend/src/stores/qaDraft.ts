export interface QaDraftContext {
  /** 预填问题的来源，例如「试卷薄弱点」「面试建议学习方向」。 */
  source?: string
}

let draft: { userId: string; text: string; context?: QaDraftContext } | null = null

export function setQaDraft(userId: string, text: string, context?: QaDraftContext) {
  draft = { userId, text, context }
}

export function peekQaDraft(userId: string): string | null {
  return draft?.userId === userId ? draft.text : null
}

export function peekQaDraftContext(userId: string): QaDraftContext | null {
  return draft?.userId === userId ? draft.context ?? null : null
}

export function takeQaDraft(userId: string): string | null {
  const value = peekQaDraft(userId)
  draft = null
  return value
}

export function clearQaDraft() { draft = null }
