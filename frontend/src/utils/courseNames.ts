const courseNames: ReadonlyMap<string, string> = new Map([
  ['demo-java-reservation', 'Java 后端与校园座位预约'],
  ['demo-vue-learning-dashboard', 'Vue 3 课程学习看板'],
  ['demo-ai-course-rag', '课程 RAG 问答与引用评估'],
  ['llm', '大模型课程'],
])

export function courseName(courseId: string) {
  return courseNames.get(courseId) ?? courseId
}

const demoQuestions: ReadonlyMap<string, string[]> = new Map([
  ['demo-java-reservation', ['预约时间片多长？学生每天最多能预约几次？', '两个学生同时抢同一个座位，怎么保证只有一人预约成功？']],
  ['demo-vue-learning-dashboard', ['课程看板每页显示几条？改筛选后怎么处理页码？', '连续切换筛选时，怎么避免较慢的旧请求覆盖新结果？']],
  ['demo-ai-course-rag', ['讲义里的 RAG 示例先召回几个候选，再保留几个？', '讲义证据不足时，应怎样回答？']],
])

export function courseExamples(courseId: string): string[] {
  if (!courseId) return ['主键和外键有什么区别？', '举例说明 Python 中的浅拷贝和深拷贝', '用一个例子解释什么是梯度下降']
  return demoQuestions.get(courseId) ?? ['这门课主要讲哪些内容？', '能用讲义中的案例说明吗？']
}
