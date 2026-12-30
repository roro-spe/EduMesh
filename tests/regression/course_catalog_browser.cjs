const assert = require('node:assert/strict')
const path = require('node:path')
const { run, apiLogin, login, pass, consoleIssues } = require('./assistant_roles_browser.cjs')

process.env.EDU_COURSE_FIXTURE = '1'
const app = 'http://127.0.0.1:5173'
const coursesEndpoint = 'http://127.0.0.1:8019/api/v1/qa/courses'
const ownCourses = ['demo-ai-course-rag', 'demo-java-reservation', 'demo-vue-learning-dashboard']
const java = 'Java 后端与校园座位预约'
const vue = 'Vue 3 课程学习看板'
const rag = '课程 RAG 问答与引用评估'
const courseSummary = url => url.pathname.endsWith('/api/v1/qa/courses') && url.searchParams.get('view') === 'summary'

async function coursePicker(page) {
  await page.locator('.chat-scope-toggle').click()
  return page.getByRole('combobox', { name: '课程', exact: true })
}

async function getCourses(role) {
  const token = await apiLogin(role)
  const res = await fetch(coursesEndpoint, { headers: { authorization: 'Bearer ' + token } })
  assert.equal(res.status, 200)
  return (await res.json()).items
}

async function apiChecks() {
  const anon = await fetch(coursesEndpoint)
  assert.ok([401, 403].includes(anon.status))
  const items = await getCourses('student')
  assert.deepEqual(items.map(course => course.course_id), ownCourses)
  assert.ok(items.every(course => course.document_count === 1))
  assert.deepEqual((await getCourses('outside')).map(course => course.course_id), ['foreign-private-course'])
  pass('authenticated catalogue scoped to tenant and non-empty course ID')
}

async function browserChecks(browser, evidence) {
  const { ctx, page } = await login(browser, 'student', { width: 390, height: 840 })
  const catalogueResponseHeaders = { 'access-control-allow-origin': app }
  try {
    await page.route(courseSummary, route => route.fulfill({
      status: 503, headers: catalogueResponseHeaders, json: { detail: '模拟课程目录失败' },
    }), { times: 1 })
    const assistantCourse = await coursePicker(page)
    await page.getByText('课程暂时无法加载。', { exact: false }).waitFor()
    assert.deepEqual(await assistantCourse.locator('option').allTextContents(), ['通用问答'])
    await page.getByRole('button', { name: '重试', exact: true }).click()
    await assistantCourse.locator('option[value="demo-java-reservation"]').waitFor({ state: 'attached' })
    assert.deepEqual(await assistantCourse.locator('option').evaluateAll(options => options.map(option => option.value)), ['', ...ownCourses])
    assert.equal(await page.getByRole('textbox', { name: '课程 ID', exact: true }).count(), 0)
    await assistantCourse.selectOption('demo-java-reservation')
    await page.getByRole('button', { name: '应用课程' }).click()
    await page.locator('.chat-scope-toggle').getByText(java, { exact: true }).waitFor()
    const assistantPrompt = page.getByRole('textbox', { name: '输入需求' })
    await assistantPrompt.fill('AI 助手 Java 草稿')
    await (await coursePicker(page)).selectOption('demo-vue-learning-dashboard')
    await page.getByRole('button', { name: '应用课程' }).click()
    await assistantPrompt.fill('AI 助手 Vue 草稿')
    await (await coursePicker(page)).selectOption('demo-java-reservation')
    await page.getByRole('button', { name: '应用课程' }).click()
    await page.reload()
    await page.locator('.chat-scope-toggle').getByText(java, { exact: true }).waitFor()
    assert.equal(await assistantPrompt.inputValue(), 'AI 助手 Java 草稿')
    await page.getByRole('combobox', { name: '回答模型' }).selectOption('local-qwen')
    await assistantPrompt.fill('查询我的最近考试成绩')
    const assistantRequest = page.waitForRequest(req => req.url().endsWith('/api/v1/chat/stream'))
    await assistantPrompt.press('Enter')
    assert.equal((await assistantRequest).postDataJSON().course_id, 'demo-java-reservation')
    await page.locator('.chat-bubble.assistant .copy-answer').last().waitFor()
    pass('student assistant dropdown retries, keeps course drafts and submits the selected course')

    await page.goto(app + '/dashboard')
    const openMenu = page.getByRole('button', { name: '打开导航菜单' })
    await openMenu.click()
    await page.getByRole('dialog').getByRole('link', { name: '课程', exact: true }).waitFor()
    await page.keyboard.press('Escape')
    await page.getByRole('dialog').waitFor({ state: 'hidden' })
    await page.locator('.tool-link[href="/courses"]').click()
    await page.getByRole('heading', { name: java }).waitFor()
    await page.getByRole('heading', { name: vue }).waitFor()
    await page.getByRole('heading', { name: rag }).waitFor()
    assert.equal(await page.getByText('foreign-private-course').count(), 0)
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390)
    await page.screenshot({ path: path.join(evidence, 'student-courses.png'), animations: 'disabled' })
    pass('student mobile sidebar and home lead to the catalogue')

    let chapterReads = 0
    await page.route('**/api/v1/qa/courses/demo-java-reservation/chapters', route => route.fulfill({
      headers: catalogueResponseHeaders,
      json: { items: [{ chapter_id: 'fixture-doc:0', title: 'Java 课程讲义' }] },
    }))
    await page.route(url => url.pathname.endsWith('/api/v1/qa/courses/demo-java-reservation/chapters/content'),
      route => {
        chapterReads++
        assert.equal(new URL(route.request().url()).searchParams.get('chapter_id'), 'fixture-doc:0')
        return route.fulfill({
          headers: catalogueResponseHeaders,
          json: { chapter_id: 'fixture-doc:0', title: 'Java 课程讲义',
            content: '课程内容：事务、并发控制与座位预约的核心流程。' },
        })
      })
    await page.reload()
    await page.getByRole('heading', { name: java }).waitFor()
    assert.equal(chapterReads, 0)
    await page.locator('.course-card').filter({ has: page.getByRole('heading', { name: java }) })
      .getByRole('link', { name: '查看课程内容', exact: true }).click()
    await page.getByRole('heading', { name: 'Java 课程讲义', exact: true }).waitFor()
    await page.getByText('课程内容：事务、并发控制与座位预约的核心流程。', { exact: true }).waitFor()
    assert.equal(chapterReads, 1)
    pass('catalogue skips chapter text until the reader opens a chapter')

    await page.getByRole('link', { name: /进入课程问答/ }).click()
    await page.waitForURL(url => url.pathname === '/qa')
    const scope = page.locator('.chat-scope-toggle')
    await scope.getByText(java, { exact: true }).waitFor()
    await page.getByRole('button', { name: '预约时间片多长？学生每天最多能预约几次？', exact: true }).waitFor()
    const textbox = page.getByRole('textbox', { name: '输入课程问题' })
    await textbox.fill('我的 Java 草稿')
    await page.getByRole('button', { name: '会话', exact: true }).click()
    await page.getByRole('dialog', { name: '问答会话' }).getByRole('button', { name: '新建会话', exact: true }).click()
    await (await coursePicker(page)).selectOption('demo-vue-learning-dashboard')
    await scope.getByText(vue, { exact: true }).waitFor()
    assert.equal(await textbox.inputValue(), '')
    await page.getByRole('combobox', { name: '回答模型' }).selectOption('local-qwen')
    await textbox.fill('讲个笑话，限一句话，主题是学习。')
    const request = page.waitForRequest(req => req.url().endsWith('/api/v1/qa/chat/stream'))
    await textbox.press('Enter')
    const body = (await request).postDataJSON()
    assert.equal(body.course_id, 'demo-vue-learning-dashboard')
    assert.equal(body.model_id, 'local-qwen')
    await page.locator('.chat-bubble.assistant .copy-answer').last().waitFor({ timeout: 120000 })
    const qaCourse = page.getByRole('combobox', { name: '课程', exact: true })
    assert.equal(await qaCourse.isDisabled(), true)
    await page.getByRole('button', { name: '新建会话', exact: true }).filter({ visible: true }).click()
    await page.route(courseSummary, route => route.fulfill({ headers: catalogueResponseHeaders, json: { items: [] } }), { times: 1 })
    const emptyCourse = await coursePicker(page)
    await page.getByText('当前教学空间还没有导入课程讲义。', { exact: true }).waitFor()
    assert.deepEqual(await emptyCourse.locator('option').allTextContents(), ['通用问答'])
    pass('QA dropdown scopes the SSE request, locks answered sessions and supports an empty course catalogue')

    await page.goto(app + '/courses')
    await page.locator('.course-card').filter({ has: page.getByRole('heading', { name: java }) })
      .getByRole('link', { name: /进入课程问答/ }).click()
    await page.waitForURL('**/qa')
    await scope.getByText(java, { exact: true }).waitFor()
    assert.equal(await textbox.inputValue(), '我的 Java 草稿')
    await page.reload()
    await scope.getByText(java, { exact: true }).waitFor()
    assert.equal(await textbox.inputValue(), '我的 Java 草稿')
    await page.screenshot({ path: path.join(evidence, 'course-question.png'), animations: 'disabled' })
    pass('different courses keep separate conversations and draft survives refresh')
  } finally { await ctx.close() }
  const teacher = await login(browser, 'teacher', { width: 1280, height: 800 })
  try {
    await teacher.page.locator('.chat-scope-toggle').click()
    await teacher.page.getByRole('textbox', { name: '课程 ID', exact: true }).waitFor()
    await teacher.page.goto(app + '/qa')
    await teacher.page.locator('.chat-scope-toggle').click()
    await teacher.page.getByRole('textbox', { name: '课程 ID', exact: true }).waitFor()
    pass('teacher manual course fields still work in the assistant and course QA')
  } finally { await teacher.ctx.close() }
  assert.deepEqual(consoleIssues, [])
  pass('browser no unhandled errors or outbound requests')
}

run({ testApi: apiChecks, testBrowser: browserChecks }).catch(error => {
  console.error(error.message)
  process.exitCode = 1
})
