import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { clearPendingMessage } from './pendingMessage'
import { clearQaDraft } from './qaDraft'

interface UserInfo {
  userId: string
  role: 'student' | 'teacher' | 'admin'
  tenantId: string
  tenantName?: string
  username?: string
}

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(localStorage.getItem('edu-agent-token'))
  const user = ref<UserInfo | null>((() => {
    try {
      return JSON.parse(localStorage.getItem('edu-agent-user') ?? 'null')
    } catch {
      return null
    }
  })())

  const isLoggedIn = computed(() => !!token.value)
  const isTeacher = computed(() =>
    user.value?.role === 'teacher'
  )

  function login(accessToken: string, userInfo: UserInfo) {
    clearPendingMessage()
    clearQaDraft()
    token.value = accessToken
    user.value = userInfo
    localStorage.setItem('edu-agent-token', accessToken)
    localStorage.setItem('edu-agent-user', JSON.stringify(userInfo))
  }

  function syncTenant(tenantId?: string | null, tenantName?: string | null) {
    if (!user.value) return
    user.value = {
      ...user.value,
      tenantId: tenantId ?? user.value.tenantId,
      tenantName: tenantName ?? user.value.tenantName,
    }
    localStorage.setItem('edu-agent-user', JSON.stringify(user.value))
  }

  function logout() {
    clearPendingMessage()
    clearQaDraft()
    token.value = null
    user.value = null
    localStorage.removeItem('edu-agent-token')
    localStorage.removeItem('edu-agent-user')
  }

  return { token, user, isLoggedIn, isTeacher, login, syncTenant, logout }
})
