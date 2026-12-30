const dateFormat = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'long', day: 'numeric' })

export function parseChatTimestamp(value?: string): number | undefined {
  if (!value || !/(?:Z|[+-]\d{2}:\d{2})$/i.test(value)) return undefined
  const time = Date.parse(value)
  return Number.isFinite(time) && time > 0 && time <= Date.now() ? time : undefined
}

export function chatDateLabel(time: number) {
  return dateFormat.format(time)
}
