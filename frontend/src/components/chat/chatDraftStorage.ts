export function readChatDrafts(key: string): Map<string, string> {
  if (!key) return new Map()
  try {
    const saved: unknown = JSON.parse(sessionStorage.getItem(key + ':drafts') ?? '[]')
    if (!Array.isArray(saved)) return new Map()
    return new Map(saved.filter((entry): entry is [string, string] =>
      Array.isArray(entry) && typeof entry[0] === 'string' && typeof entry[1] === 'string',
    ).map(([id, draft]) => [id, draft.slice(0, 2000)] as const))
  } catch {
    return new Map()
  }
}

export function saveChatDrafts(
  key: string,
  drafts: Iterable<readonly [string, string]>,
  { keepEmpty = false } = {},
) {
  if (!key) return
  try {
    const entries = Array.from(drafts).filter(([, draft]) => keepEmpty || draft.length > 0)
    if (entries.length) sessionStorage.setItem(key + ':drafts', JSON.stringify(entries))
    else sessionStorage.removeItem(key + ':drafts')
  } catch {
    // In-memory drafts are still available when storage is disabled.
  }
}
