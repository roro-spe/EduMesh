import { onUnmounted, ref, watch } from 'vue'
import client from '@/api/client'
import { useAuthStore } from '@/stores/auth'

export interface CatalogCourse {
  course_id: string
  title?: string
  description?: string
  document_count: number
}

export function useCourseCatalog() {
  const auth = useAuthStore()
  const items = ref<CatalogCourse[]>([])
  const loading = ref(false)
  const failed = ref(false)
  let request: AbortController | undefined

  async function load() {
    request?.abort()
    items.value = []
    failed.value = false
    loading.value = Boolean(auth.user)
    if (!auth.user) return

    const current = new AbortController()
    request = current
    try {
      const { data } = await client.get<{ items: CatalogCourse[] }>('/qa/courses', {
        signal: current.signal, params: { view: 'summary' },
      })
      if (!current.signal.aborted) items.value = data.items
    } catch {
      if (!current.signal.aborted) failed.value = true
    } finally {
      if (!current.signal.aborted) loading.value = false
    }
  }

  watch(() => auth.user, load, { immediate: true })
  onUnmounted(() => request?.abort())
  return { items, loading, failed, load }
}
