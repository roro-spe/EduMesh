import { ChatDotRound, Collection, Compass, Document, House, MagicStick, Microphone, Postcard } from '@element-plus/icons-vue'
import type { NavItem, Workspace } from '@/components/layout/navigation'

const homeItem: NavItem = { key: 'home', to: { path: '/dashboard' }, label: '首页', icon: House }
const studentPrimary: NavItem[] = [
  homeItem,
  { key: 'chat', to: { path: '/chat' }, label: 'AI 助手', icon: MagicStick },
]
const studentLearning: NavItem[] = [
  { key: 'courses', to: { path: '/courses' }, label: '课程', icon: Collection },
  { key: 'qa', to: { path: '/qa' }, label: '课程问答', icon: ChatDotRound },
  { key: 'learning', to: { path: '/learning' }, label: '学习中心', icon: Compass },
  { key: 'exam', to: { path: '/exam' }, label: '答卷与成绩', icon: Document },
]
const studentCareer: NavItem[] = [
  { key: 'resume', to: { path: '/resume' }, label: '简历审查', icon: Postcard },
  { key: 'interview', to: { path: '/interview' }, label: '模拟面试', icon: Microphone },
]

export const studentWorkspace: Workspace = {
  title: '学习工作台',
  accountLabel: '学生账户',
  groups: [
    { key: 'student-primary', label: '', items: studentPrimary },
    { key: 'student-learning', label: '学习中心', items: studentLearning },
    { key: 'student-career', label: '职业成长', items: studentCareer },
  ],
}
