import { createRouter, createWebHistory } from 'vue-router'
import { ElMessage } from 'element-plus'
import { studentRoutes } from '@/student/router'
import { teacherRoutes } from '@/teacher/router'
import { rolePage } from './rolePage'
import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/auth/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/',
      component: () => import('@/components/layout/AppLayout.vue'),
      meta: { requiresAuth: true },
      children: [
        {
          path: '',
          redirect: '/dashboard',
        },
        {
          path: 'dashboard',
          name: 'dashboard',
          component: rolePage('DashboardEntry', {
            student: () => import('@/student/views/StudentDashboard.vue'),
            teacher: () => import('@/teacher/views/TeacherDashboard.vue'),
          }),
        },
        {
          path: 'chat',
          name: 'chat',
          component: rolePage('AssistantEntry', {
            student: () => import('@/student/views/StudentAssistant.vue'),
            teacher: () => import('@/teacher/views/TeacherAssistant.vue'),
          }),
        },
        {
          path: 'qa',
          name: 'qa',
          component: rolePage('QAEntry', {
            student: () => import('@/student/views/StudentQA.vue'),
            teacher: () => import('@/teacher/views/TeacherQA.vue'),
          }),
        },
        {
          path: 'courses',
          name: 'courses',
          component: () => import('@/shared/views/CourseCatalogView.vue'),
        },
        ...studentRoutes,
        ...teacherRoutes,
      ],
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: '/dashboard',
    },
  ],
})

router.beforeEach((to, _from, next) => {
  const auth = useAuthStore()

  if (to.meta.public) {
    if (auth.isLoggedIn && to.name === 'login') return next('/dashboard')
    return next()
  }

  if (!auth.isLoggedIn) {
    if (to.name === 'student-profile') return next({ name: 'login', query: { next: 'profile' } })
    if (to.name === 'learning') return next({ name: 'login', query: { next: 'learning' } })
    const examId = to.name === 'exam' ? to.query.exam_id : undefined
    if (to.name === 'join-class') return next({ name: 'login', query: { class_id: String(to.params.classId) } })
    const query = examId === undefined ? {} : { exam_id: typeof examId === 'string' ? examId : '' }
    return next({ name: 'login', query })
  }

  if (to.name === 'learning' && auth.isTeacher) return next({ name: 'teacher-classes', replace: true })
  if (to.meta.requiresStudent && auth.user?.role !== 'student') {
    ElMessage.warning(to.name === 'student-profile' ? '仅学生可访问个人中心' : '仅学生可访问该页面')
    return next({ name: 'dashboard', replace: true })
  }
  if (to.meta.requiresTeacher && !auth.isTeacher) return next('/dashboard')

  next()
})

export default router

