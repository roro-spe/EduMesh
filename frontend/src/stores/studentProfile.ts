import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { studentProfileApi, type StudentProfile } from '@/student/api/profile'

const prefillKey = (userId: string) => `edu-agent-profile-prefill:${userId}`

function readPrefillFlag(userId: string): boolean {
  try {
    return localStorage.getItem(prefillKey(userId)) === '1'
  } catch {
    return false
  }
}

export const useStudentProfileStore = defineStore('studentProfile', () => {
  const auth = useAuthStore()
  const profile = ref<StudentProfile | null>(null)
  const loadedFor = ref('')
  const allowCareerPrefill = ref(false)
  let inFlight: Promise<void> | null = null
  let controller: AbortController | null = null

  const accountKey = () =>
    auth.user && auth.user.role === 'student' && auth.token
      ? `${auth.user.tenantId}:${auth.user.userId}`
      : ''

  const nickname = computed(() => profile.value?.nickname?.trim() || '')
  const targetPosition = computed(() => profile.value?.target_position?.trim() || '')
  const prefillTargetPosition = computed(() =>
    allowCareerPrefill.value ? targetPosition.value : '',
  )

  function syncPrefillFlag() {
    allowCareerPrefill.value = auth.user?.role === 'student' && auth.user.userId
      ? readPrefillFlag(auth.user.userId)
      : false
  }

  function setAllowCareerPrefill(enabled: boolean) {
    allowCareerPrefill.value = enabled
    const userId = auth.user?.role === 'student' ? auth.user.userId : ''
    if (!userId) return
    try {
      if (enabled) localStorage.setItem(prefillKey(userId), '1')
      else localStorage.removeItem(prefillKey(userId))
    } catch {
      // Ignore storage quota or privacy-mode errors.
    }
  }

  function setProfile(next: StudentProfile) {
    profile.value = { ...next }
    const key = accountKey()
    if (key) loadedFor.value = key
    syncPrefillFlag()
  }

  function reset() {
    controller?.abort()
    controller = null
    profile.value = null
    loadedFor.value = ''
    allowCareerPrefill.value = false
    inFlight = null
  }

  async function ensureLoaded() {
    const key = accountKey()
    if (!key || !auth.token) {
      reset()
      return
    }
    syncPrefillFlag()
    if (loadedFor.value === key) return
    if (inFlight) return inFlight
    const token = auth.token
    const currentController = new AbortController()
    controller = currentController
    inFlight = (async () => {
      try {
        const data = await studentProfileApi.get(token, currentController.signal)
        if (!currentController.signal.aborted && accountKey() === key && auth.token === token) {
          profile.value = data
          loadedFor.value = key
        }
      } catch {
        // Keep layout and career pages working if profile fetch fails.
      } finally {
        if (controller === currentController) {
          controller = null
          inFlight = null
        }
      }
    })()
    return inFlight
  }

  return {
    profile,
    allowCareerPrefill,
    nickname,
    targetPosition,
    prefillTargetPosition,
    ensureLoaded,
    setProfile,
    setAllowCareerPrefill,
    reset,
  }
})
