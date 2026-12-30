import type { RouteRecordRaw } from 'vue-router'

export const teacherRoutes: RouteRecordRaw[] = [
  {
    path: 'teacher/courses',
    name: 'teacher-courses',
    component: () => import('@/teacher/views/CourseManagementView.vue'),
    meta: { requiresTeacher: true },
  },
  {
    path: 'teacher/classes',
    name: 'teacher-classes',
    component: () => import('@/teacher/views/TeachingClassView.vue'),
    meta: { requiresTeacher: true },
  },
  {
    path: 'teacher/exams',
    name: 'teacher-exams',
    component: () => import('@/teacher/views/ExamManagementView.vue'),
    meta: { requiresTeacher: true },
  },
  {
    path: 'teacher/exam-review',
    name: 'teacher-exam-review',
    component: () => import('@/teacher/views/ExamReviewView.vue'),
    meta: { requiresTeacher: true },
  },
  {
    path: 'teacher/knowledge-pending',
    name: 'teacher-knowledge-pending',
    component: () => import('@/teacher/views/KnowledgePendingView.vue'),
    meta: { requiresTeacher: true },
  },
  {
    path: 'teacher/org-admin',
    name: 'teacher-org-admin',
    component: () => import('@/teacher/views/TenantAdminView.vue'),
    meta: { requiresTeacher: true },
  },
]
