import type { RouteRecordRaw } from 'vue-router'

export const studentRoutes: RouteRecordRaw[] = [
  {
    path: 'profile',
    name: 'student-profile',
    meta: { requiresStudent: true },
    component: () => import('@/student/views/StudentProfileView.vue'),
  },
  {
    path: 'learning',
    name: 'learning',
    component: () => import('@/student/views/LearningCenterView.vue'),
  },
  {
    path: 'join-class/:classId',
    name: 'join-class',
    meta: { requiresStudent: true },
    component: () => import('@/student/views/JoinClassView.vue'),
  },
  // 答卷与成绩
  {
    path: 'exam',
    name: 'exam',
    meta: { requiresStudent: true },
    component: () => import('@/student/views/exam/ExamSubmitView.vue'),
  },
  {
    path: 'exam/:submissionId',
    name: 'exam-result',
    meta: { requiresStudent: true },
    component: () => import('@/student/views/exam/ExamResultView.vue'),
  },
  // 简历审查
  {
    path: 'resume',
    name: 'resume',
    meta: { requiresStudent: true },
    component: () => import('@/student/views/resume/ResumeUploadView.vue'),
  },
  {
    path: 'resume/:reviewId',
    name: 'resume-report',
    meta: { requiresStudent: true },
    component: () => import('@/student/views/resume/ResumeReportView.vue'),
  },
  // 模拟面试
  {
    path: 'interview',
    name: 'interview',
    meta: { requiresStudent: true },
    component: () => import('@/student/views/interview/InterviewSetupView.vue'),
  },
  {
    path: 'interview/:sessionId',
    name: 'interview-chat',
    meta: { requiresStudent: true },
    component: () => import('@/student/views/interview/InterviewChatView.vue'),
  },
]
