import { defineAsyncComponent, defineComponent, h, type AsyncComponentLoader } from 'vue'
import { useAuthStore } from '@/stores/auth'

// 同一网址可在退出后换角色登录。分别缓存两个组件，避免复用首次登录的页面。
function lazyPage(loader: AsyncComponentLoader) {
  return defineAsyncComponent({
    loader,
    delay: 0,
    loadingComponent: () => h('p', { role: 'status' }, '正在加载页面…'),
  })
}

export function rolePage(name: string, pages: Record<'student' | 'teacher', AsyncComponentLoader>) {
  const student = lazyPage(pages.student)
  const teacher = lazyPage(pages.teacher)
  return defineComponent({
    name,
    setup() {
      const auth = useAuthStore()
      return () => auth.isLoggedIn ? h(auth.isTeacher ? teacher : student) : null
    },
  })
}
