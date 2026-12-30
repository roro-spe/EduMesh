const pad = (value: number) => String(value).padStart(2, '0')

/** 把后端返回的 ISO 时间显示为统一的本地时间：2026年12月18日 11:24 */
export function formatDateTime(value?: string | null, fallback = '时间未知'): string {
  if (!value) return fallback
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return fallback
  return `${date.getFullYear()}年${pad(date.getMonth() + 1)}月${pad(date.getDate())}日 ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** 表格内使用的紧凑时间：2026-12-18 11:24，避免列宽不足时折行。 */
export function formatCompactDateTime(value?: string | null, fallback = '时间未知'): string {
  if (!value) return fallback
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return fallback
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** 登录输入可能是邮箱，显示时只保留 @ 前的名称部分。 */
export function friendlyName(value?: string | null): string {
  const raw = value?.trim() ?? ''
  if (!raw) return ''
  const at = raw.indexOf('@')
  return at > 0 ? raw.slice(0, at) : raw
}

/** 短 ID 展示，避免 36 位 UUID 撑破列表布局。 */
export function shortId(value?: string | null, length = 8): string {
  const text = (value ?? '').trim()
  return text.length > length ? text.slice(0, length) : text
}
