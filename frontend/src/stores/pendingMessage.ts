let pending: { userId: string; text: string } | null = null

export function setPendingMessage(userId: string, text: string) {
  pending = { userId, text }
}

export function takePendingMessage(userId: string): string | null {
  const message = pending
  pending = null
  return message?.userId === userId ? message.text : null
}

export function peekPendingMessage(userId: string): string | null {
  return pending?.userId === userId ? pending.text : null
}

export function clearPendingMessage() {
  pending = null
}
