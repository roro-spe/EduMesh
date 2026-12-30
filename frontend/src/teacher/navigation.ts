import { ChatDotRound, Collection, DataAnalysis, Document, DocumentChecked, House, MagicStick, Reading, Setting, Share } from '@element-plus/icons-vue'
import type { NavItem, Workspace } from '@/components/layout/navigation'

const homeItem: NavItem = { key: 'home', to: { path: '/dashboard' }, label: '首页', icon: House }
const teacherWorkflow: NavItem[] = [
  { key: 'teacher-courses', to: { path: '/teacher/courses' }, label: '课程管理', icon: Reading },
  { key: 'teacher-classes', to: { path: '/teacher/classes' }, label: '班级学情', icon: DataAnalysis },
  { key: 'teacher-exams', to: { path: '/teacher/exams' }, label: '试卷管理', icon: Document },
  { key: 'teacher-share', to: { path: '/teacher/exam-review', query: { share: '1' } }, label: '分享试卷', icon: Share, active: query => query.share === '1' },
  { key: 'teacher-review', to: { path: '/teacher/exam-review' }, label: '复核与发布成绩', icon: DocumentChecked, active: query => query.share !== '1' },
  { key: 'teacher-knowledge', to: { path: '/teacher/knowledge-pending' }, label: '知识补充', icon: Collection },
]
const teacherSupport: NavItem[] = [
  { key: 'chat', to: { path: '/chat' }, label: 'AI 助手', icon: MagicStick },
  { key: 'qa', to: { path: '/qa' }, label: '课程问答', icon: ChatDotRound },
  { key: 'teacher-org-admin', to: { path: '/teacher/org-admin' }, label: '机构与 AI 用量', icon: Setting },
]

export const teacherWorkspace: Workspace = {
  title: '教学工作台',
  accountLabel: '教师账户',
  groups: [
    { key: 'teacher-home', label: '', items: [homeItem] },
    { key: 'teacher-workflow', label: '教学任务', items: teacherWorkflow },
    { key: 'teacher-support', label: '教学辅助', items: teacherSupport },
  ],
}
