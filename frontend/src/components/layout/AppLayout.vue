<template>
  <el-container class="app-layout" :data-role="auth.isTeacher ? 'teacher' : 'student'">
    <a class="skip-link" href="#workspace-content" @click.prevent="focusContent">跳到主要内容</a>
    <el-aside width="216px" class="sidebar-aside">
      <Sidebar :groups="workspace.groups" :teacher="auth.isTeacher" @navigate="handleNavigation" />
    </el-aside>
    <el-container direction="vertical" class="workspace">
      <el-header class="app-header">
        <div class="header-leading">
          <button ref="menuButton" class="mobile-menu" type="button" :aria-expanded="menuOpen" aria-label="打开导航菜单" @click="menuOpen = true">
            <el-icon aria-hidden="true"><Menu /></el-icon>
          </button>
          <span class="header-title">{{ route.name === 'chat' ? 'AI 助手' : workspace.title }}</span>
        </div>
        <div class="header-account">
        <div class="header-date">
          <el-icon aria-hidden="true"><Calendar /></el-icon>
          <time :datetime="dateValue">{{ formattedDate }}</time>
        </div>
        <el-dropdown trigger="click" @command="handleCommand">
          <button class="account-button" type="button" :aria-label="`${displayName}，账户菜单`">
            <span class="account-avatar" :class="{ 'account-avatar-teacher': auth.isTeacher }" aria-hidden="true">{{ avatarInitial }}</span>
            <span class="account-name">{{ displayName }}</span>
            <el-icon aria-hidden="true"><ArrowDown /></el-icon>
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item v-if="auth.user?.role === 'student'" command="profile" :icon="User">个人中心</el-dropdown-item>
              <el-dropdown-item command="logout" :icon="SwitchButton" :divided="auth.user?.role === 'student'">退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        </div>
      </el-header>

      <div class="nav-progress-bar" :class="{ active: navigating }" aria-hidden="true" />
      <main id="workspace-content" ref="main" class="el-main app-main" :class="{ 'app-main-chat': isChatPage }" tabindex="-1"
        @wheel.passive="cancelScrollRestore" @touchstart.passive="cancelScrollRestore"
        @pointerdown="cancelScrollRestore" @keydown="cancelScrollRestore">
        <section v-if="pageRenderFailed" class="page-render-error" role="alert">
          <p>页面暂时无法显示。</p>
          <el-button type="primary" @click="retryPageRender">重试加载</el-button>
        </section>
        <router-view v-else v-slot="{ Component }" :key="routerViewKey">
          <Transition name="workspace-page" :css="!isChatPage">
            <KeepAlive include="QAEntry,AssistantEntry">
              <component :is="Component" />
            </KeepAlive>
          </Transition>
        </router-view>
      </main>
    </el-container>

    <el-drawer v-model="menuOpen" class="nav-drawer" direction="ltr" size="min(84vw, 300px)" title="EduMesh" append-to-body @closed="restoreMenuFocus">
      <Sidebar :groups="workspace.groups" :teacher="auth.isTeacher" mobile @navigate="handleNavigation" />
    </el-drawer>
  </el-container>
</template>

<script setup lang="ts">
import { computed, nextTick, onErrorCaptured, onMounted, onUnmounted, ref, watch } from 'vue'
import { ArrowDown, Calendar, Menu, SwitchButton, User } from '@element-plus/icons-vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { authApi } from '@/api/auth'
import { useStudentProfileStore } from '@/stores/studentProfile'
import { friendlyName } from '@/utils/format'
import Sidebar from './Sidebar.vue'
import { studentWorkspace } from '@/student/navigation'
import { teacherWorkspace } from '@/teacher/navigation'

const auth = useAuthStore()
onMounted(async () => {
  const token = auth.token
  if (!token) return
  try {
    const { data } = await authApi.me()
    if (auth.token === token) auth.syncTenant(data.tenant_id, data.tenant_name)
  } catch {
    // Retain locally saved identity when the server is temporarily unavailable.
  }
})
const profileStore = useStudentProfileStore()
const workspace = computed(() => auth.isTeacher ? teacherWorkspace : studentWorkspace)
const displayName = computed(() => {
  if (auth.user?.role === 'student' && profileStore.nickname) return profileStore.nickname
  return friendlyName(auth.user?.username) || workspace.value.accountLabel
})
const avatarInitial = computed(() => Array.from(displayName.value)[0]?.toUpperCase() || '用')
const now = ref(new Date())
const formattedDate = computed(() => new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' }).format(now.value))
const dateValue = computed(() => `${now.value.getFullYear()}-${String(now.value.getMonth() + 1).padStart(2, '0')}-${String(now.value.getDate()).padStart(2, '0')}`)
const dateTimer = setInterval(() => { now.value = new Date() }, 60_000)
const router = useRouter()
const route = useRoute()
const isChatPage = computed(() => route.name === 'chat' || route.name === 'qa')
const main = ref<HTMLElement>()
const menuOpen = ref(false)
const menuButton = ref<HTMLButtonElement>()
const navigating = ref(false)
const routerViewKey = ref(0)
const pageRenderFailed = ref(false)
let lastRecoveryAt = 0
const scrollPositions = new Map<string, number>()
const account = computed(() => JSON.stringify([auth.user?.tenantId, auth.user?.userId, auth.user?.role]))
let restoreObserver: ResizeObserver | undefined
let restoreTimer: ReturnType<typeof setTimeout> | undefined
let currentEntry = Number(router.options.history.state.position)
let historyTraversal = false
let navigationFromDrawer = false
let focusAfterNavigation = false

function restoreMenuFocus() {
  if (navigationFromDrawer) focusContent()
  else menuButton.value?.focus()
  navigationFromDrawer = false
}

function handleNavigation(event: MouseEvent) {
  if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey || event.button !== 0) return
  if (menuOpen.value) {
    navigationFromDrawer = true
    menuOpen.value = false
  } else {
    focusAfterNavigation = event.detail === 0
  }
}

function cancelScrollRestore() {
  restoreObserver?.disconnect()
  if (restoreTimer !== undefined) clearTimeout(restoreTimer)
}

function restoreScroll(top: number) {
  const container = main.value
  if (!container) return
  container.scrollTop = top
  if (Math.abs(container.scrollTop - top) < 1 || !container.lastElementChild) return

  // A history entry may render a loading state before its full page has mounted.
  restoreObserver = new ResizeObserver(() => {
    container.scrollTop = top
    if (Math.abs(container.scrollTop - top) < 1) cancelScrollRestore()
  })
  restoreObserver.observe(container.lastElementChild)
  restoreTimer = setTimeout(cancelScrollRestore, 2500)
}

watch([account, () => auth.token], () => {
  cancelScrollRestore()
  scrollPositions.clear()
  profileStore.reset()
  if (auth.user?.role === 'student' && auth.token) void profileStore.ensureLoaded()
}, { flush: 'sync', immediate: true })

const unhookHistory = router.options.history.listen(() => { historyTraversal = true })
const unhookBefore = router.beforeEach((_to, from) => {
  navigating.value = true
  cancelScrollRestore()
  if (main.value && from.name !== 'chat' && from.name !== 'qa') {
    scrollPositions.set(`${currentEntry}:${from.fullPath}`, main.value.scrollTop)
    if (scrollPositions.size > 100) {
      const oldest = scrollPositions.keys().next().value
      if (oldest !== undefined) scrollPositions.delete(oldest)
    }
  }
})
const unhookAfter = router.afterEach(async (to, from, failure) => {
  navigating.value = false
  const shouldFocus = focusAfterNavigation
  const restorePreviousPosition = historyTraversal
  focusAfterNavigation = false
  historyTraversal = false
  if (failure) return
  if (pageRenderFailed.value && to.path !== from.path) retryPageRender()
  menuOpen.value = false
  currentEntry = Number(router.options.history.state.position)
  const targetAccount = account.value
  const entryKey = `${currentEntry}:${to.fullPath}`
  const top = restorePreviousPosition ? scrollPositions.get(entryKey) ?? 0 : 0
  if (!restorePreviousPosition) scrollPositions.delete(entryKey)
  await nextTick()
  if (router.currentRoute.value !== to || targetAccount !== account.value) return
  if (isChatPage.value) {
    if (!pageRenderFailed.value && main.value && !main.value.firstElementChild) {
      routerViewKey.value++
      await nextTick()
      if (router.currentRoute.value !== to || targetAccount !== account.value) return
      if (main.value && !main.value.firstElementChild) pageRenderFailed.value = true
    }
  } else restoreScroll(top)
  if (shouldFocus) focusContent()
})
const unhookError = router.onError(() => {
  navigating.value = false
  historyTraversal = false
  focusAfterNavigation = false
})
onUnmounted(() => {
  clearInterval(dateTimer)
  cancelScrollRestore()
  unhookBefore()
  unhookAfter()
  unhookError()
  unhookHistory()
})

onErrorCaptured((error) => {
  const now = Date.now()
  if (now - lastRecoveryAt <= 500) {
    pageRenderFailed.value = true
    return false
  }
  console.error('[EduMesh] 页面恢复', error)
  lastRecoveryAt = now
  routerViewKey.value++
  return false
})

function retryPageRender() {
  lastRecoveryAt = 0
  pageRenderFailed.value = false
  routerViewKey.value++
}

function focusContent() {
  main.value?.focus({ preventScroll: true })
}

function handleCommand(cmd: string) {
  if (cmd === 'profile') {
    focusAfterNavigation = true
    void router.push({ name: 'student-profile' })
    return
  }
  if (cmd !== 'logout') return
  profileStore.reset()
  auth.logout()
  void router.replace('/login')
}
</script>

<style scoped>
.app-layout { height: 100vh; height: 100dvh; overflow: hidden; }
.skip-link { position: fixed; z-index: 5; top: 10px; left: 10px; padding: 10px 14px; border-radius: 8px; background: var(--edu-surface); color: var(--edu-ink); transform: translateY(-160%); }
.skip-link:focus { transform: none; }
.sidebar-aside { background: var(--edu-surface); border-right: 1px solid var(--edu-border); overflow-y: auto; }
.workspace { min-width: 0; }
.app-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; height: 74px; padding: 0 clamp(12px, 3vw, 32px); background: var(--edu-surface); border-bottom: 1px solid var(--edu-border); }
.header-leading { display: flex; align-items: center; gap: 10px; min-width: 0; }
.header-title { color: var(--edu-ink); font-size: 15px; font-weight: 700; white-space: nowrap; }
.mobile-menu, .account-button { min-height: 44px; border: 0; border-radius: 9px; background: transparent; color: var(--edu-ink); cursor: pointer; }
.mobile-menu { display: none; width: 44px; place-items: center; font-size: 20px; }
.header-account { display: flex; align-items: center; min-width: 0; gap: 20px; }
.header-date { display: flex; align-items: center; gap: 9px; padding-right: 20px; border-right: 1px solid var(--edu-border); color: var(--edu-muted); font-size: 14px; white-space: nowrap; }
.header-date .el-icon { font-size: 19px; }
.account-button { display: flex; align-items: center; gap: 11px; padding: 0 5px; font-size: 15px; font-weight: 650; max-width: min(42vw, 240px); }
.account-avatar { display: grid; place-items: center; flex: none; width: 38px; height: 38px; border: 3px solid #fff; border-radius: 50%; background: #c6d4ff; color: #304f9d; box-shadow: 0 0 0 1px #d8e4ff; font-size: 17px; }
.account-avatar-teacher { background: #afe9e6; color: #087a79; }
.account-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mobile-menu:hover, .account-button:hover { background: var(--edu-soft); }
.nav-progress-bar { height: 3px; flex-shrink: 0; background: transparent; overflow: hidden; }
.nav-progress-bar.active::after { content: ''; display: block; height: 100%; width: 40%; background: var(--edu-accent); animation: nav-scan .9s ease-in-out infinite; }
@keyframes nav-scan { from { transform: translateX(-100%); } to { transform: translateX(350%); } }
.app-main { overflow-y: auto; padding: clamp(14px, 2.4vw, 34px); }
.app-main:focus-visible { outline-offset: -2px; }
.page-render-error { margin: 16px auto; text-align: center; }
.workspace-page-enter-active { transition: opacity 160ms ease; }
.workspace-page-enter-from { opacity: 0; }
@media (max-width: 900px) {
  .sidebar-aside { display: none; }
  .mobile-menu { display: grid; }
  .app-header { height: 54px; }
}
@media (max-width: 600px) {
  .header-date, .account-name, .account-button > .el-icon { display: none; }
  .header-account { gap: 0; }
  .account-button { padding: 0 3px; }
  .account-button { min-width: 44px; justify-content: center; }
}
@media (prefers-reduced-motion: reduce) {
  .nav-progress-bar.active::after { width: 100%; animation: none; }
}
:global(.nav-drawer .el-drawer__header) { padding: 14px 18px 10px 22px; }
:global(.nav-drawer .el-drawer__body) { padding: 8px 0 16px; }
:global(.el-dropdown__popper .el-dropdown-menu) { background: var(--edu-surface); }
</style>
