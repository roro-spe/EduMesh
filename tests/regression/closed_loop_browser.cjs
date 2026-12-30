// Production UI and isolated HTTP app. Run from the project root after npm build.
const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const { randomUUID } = require('node:crypto')
const { createReadStream, existsSync, mkdirSync, statSync } = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { chromium } = require(process.env.EDU_PLAYWRIGHT_PACKAGE || 'playwright')

const backendPort = 8119
const sitePort = 5183
const origin = `http://127.0.0.1:${sitePort}`
const dist = path.resolve(process.env.EDU_TEST_DIST || 'frontend/dist')
const output = process.env.EDU_CLOSED_LOOP_ARTIFACTS
const prefix = `closed-ui-${randomUUID().slice(0, 8)}`
const password = randomUUID()

const mime = {
  '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml',
  '.html': 'text/html; charset=utf-8', '.woff2': 'font/woff2', '.png': 'image/png',
}

function serve(request, response) {
  const url = new URL(request.url, origin)
  if (/^\/(api|fixture)\//.test(url.pathname)) {
    const proxy = http.request({
      hostname: '127.0.0.1', port: backendPort, method: request.method, path: request.url, headers: request.headers,
    }, (reply) => {
      response.writeHead(reply.statusCode, reply.headers)
      reply.pipe(response)
    })
    proxy.on('error', () => { if (!response.headersSent) response.writeHead(502); response.end() })
    request.pipe(proxy)
    return
  }
  const target = path.resolve(dist, '.' + decodeURIComponent(url.pathname))
  if (!target.startsWith(dist + path.sep) && target !== dist) {
    response.writeHead(404).end()
    return
  }
  const file = existsSync(target) && statSync(target).isFile() ? target : path.join(dist, 'index.html')
  response.setHeader('content-type', mime[path.extname(file)] || 'application/octet-stream')
  createReadStream(file).pipe(response)
}

async function waitForFixture(process) {
  for (let attempt = 0; attempt < 70; attempt++) {
    if (process.exitCode !== null) throw Error('Isolated fixture exited')
    try {
      const reply = await fetch(origin + '/fixture/ready', { signal: AbortSignal.timeout(1000) })
      if (reply.ok) return reply.json()
    } catch {}
    await new Promise(resolve => setTimeout(resolve, 500))
  }
  throw Error('Dedicated fixture did not start')
}

async function login(browser, role, viewport) {
  const context = await browser.newContext({ viewport })
  await context.route('**/*', route => route.request().url().startsWith(origin) ? route.continue() : route.abort())
  const page = await context.newPage()
  await page.goto(origin + '/login')
  await signIn(page, role)
  return { context, page }
}

async function signIn(page, role, destination = '**/dashboard') {
  await page.getByPlaceholder('请输入用户名或邮箱').fill(`${prefix}-${role}`)
  await page.locator('input[type=password]').fill(password)
  await page.locator('button[type=submit]').click()
  await page.waitForURL(destination)
}

async function ask(page, message) {
  await page.getByRole('textbox', { name: '输入需求' }).fill(message)
  await page.getByRole('button', { name: '发送', exact: true }).click()
  const card = page.getByRole('region', { name: '助手任务编排' }).last()
  await card.getByText('待确认', { exact: true }).first().waitFor()
  return card
}

async function run() {
  assert.ok(output && existsSync(path.join(dist, 'index.html')), 'Set artifact path and build the frontend first')
  mkdirSync(output, { recursive: true })
  const server = http.createServer(serve)
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(sitePort, '127.0.0.1', resolve)
  })
  const backend = spawn(path.resolve('.venv/Scripts/python.exe'), ['-B', '-m', 'tests.regression.closed_loop_fixture'], {
    windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
    env: { ...process.env, PYTHONUTF8: '1', EDU_CLOSED_LOOP_PREFIX: prefix, EDU_CLOSED_LOOP_PASSWORD: password },
  })
  backend.stderr.pipe(process.stderr)
  let browser
  let context
  let failures = 0
  let groups = 0
  let editedVersionId
  try {
    const fixture = await waitForFixture(backend)
    browser = await chromium.launch({ executablePath: process.env.EDU_CHROMIUM_EXECUTABLE, headless: true })
    const student = await login(browser, 'student', { width: 1280, height: 900 })
    context = student.context
    const { page } = student
    page.setDefaultTimeout(7500)
    async function check(label, test) {
      groups++
      try {
        await test()
        console.log(`PASS ${label}`)
      } catch (error) {
        failures++
        await page.screenshot({ path: path.join(output, `${label.split(' ')[0]}-failure.png`) }).catch(() => {})
        console.log(`FAIL ${label}: ${error.message}`)
      }
    }
    await check('B01 course progress and reload', async () => {
      await page.goto(origin + '/courses')
      const card = page.locator('.course-card').filter({ hasText: 'qa-closed-loop-course' })
      await card.getByRole('link', { name: '查看课程内容', exact: true }).click()
      await page.getByRole('navigation', { name: '章节目录' }).getByRole('link', { name: '隔离验收讲义' }).waitFor()
      const progressSelect = page.getByLabel('隔离验收讲义进度', { exact: true })
      await progressSelect.selectOption('completed')
      await page.getByText('章节进度已保存', { exact: true }).waitFor()
      await page.reload()
      await page.getByRole('navigation', { name: '章节目录' }).getByRole('link', { name: /隔离验收讲义.*已完成/ }).waitFor()
      assert.equal(await progressSelect.inputValue(), 'completed')
      await page.getByText(/第一节：数据库事务/).waitFor()
    })
    await check('B02 exam weak point to task to scored retest', async () => {
      await page.goto(`${origin}/exam/${fixture.submission}`)
      const weak = page.getByRole('listitem').filter({ hasText: '事务一致性' }).first()
      await weak.getByRole('button', { name: '加入学习任务' }).click()
      await weak.getByRole('button', { name: '已加入任务' }).waitFor()
      await page.goto(origin + '/learning')
      const pending = page.locator('article').filter({ hasText: '事务一致性' })
      await pending.getByRole('button', { name: '标记完成', exact: true }).first().click()
      await page.getByRole('button', { name: '生成复测草稿', exact: true }).first().click()
      const dialog = page.getByRole('dialog')
      await dialog.getByText(/正确示例/).waitFor()
      await dialog.getByRole('button', { name: '确认创建并开始' }).click()
      await dialog.getByPlaceholder('填写你的答案').fill('B')
      await dialog.getByRole('button', { name: '提交作答' }).click()
      await dialog.getByText(/提高 10 分/).waitFor()
      await page.screenshot({ path: path.join(output, 'retest-comparison.png') })
    })
    await check('B03 PDF original, edited version and real worker review', async () => {
      await page.goto(origin + '/resume')
      const pdf = Buffer.from(await (await fetch(origin + '/fixture/resume.pdf')).arrayBuffer())
      await page.locator('input[type=file]').setInputFiles({ name: 'synthetic.pdf', mimeType: 'application/pdf', buffer: pdf })
      await page.getByRole('button', { name: '开始审查', exact: true }).click()
      await page.getByRole('heading', { name: '六维评分', exact: true }).waitFor({ timeout: 18000 })
      await page.getByText(/对应版本：V1/).waitFor()
      await page.goto(origin + '/resume')
      await page.getByRole('button', { name: '基于此版本编辑' }).first().click()
      const dialog = page.getByRole('dialog')
      await dialog.getByRole('textbox', { name: '新版本名称' }).fill('浏览器验收修改版')
      const content = dialog.getByRole('textbox', { name: '简历内容' })
      const original = await content.inputValue()
      assert.ok(original.trim())
      const edited = `${original.trimEnd()}\n浏览器合成验证：编写事务回归用例。`
      await content.fill(edited)
      const saved = page.waitForResponse(response => response.url().endsWith('/api/v1/resume/versions')
        && response.request().method() === 'POST')
      await dialog.getByRole('button', { name: '确认保存新版本' }).click()
      const savedResponse = await saved
      assert.equal(savedResponse.status(), 201)
      editedVersionId = (await savedResponse.json()).id
      assert.ok(editedVersionId)
      const version = page.locator('article').filter({ hasText: '浏览器验收修改版' })
      await version.getByText('关联面试：0', { exact: true }).waitFor()
      await version.getByRole('button', { name: '查看与父版本对比' }).click()
      const comparison = page.getByRole('dialog', { name: 'V2 与父版本对比' })
      await comparison.getByRole('heading', { name: /^父版本 V1/ }).waitFor()
      await comparison.getByRole('heading', { name: /^当前版本 V2.*浏览器验收修改版/ }).waitFor()
      assert.equal((await comparison.getByLabel('父版本简历正文').textContent()).trimEnd(), original.trimEnd())
      assert.equal(await comparison.getByLabel('当前版本简历正文').textContent(), edited)
      await page.screenshot({ path: path.join(output, 'resume-version-comparison.png') })
      await comparison.getByRole('button', { name: '关闭对比' }).click()
      await version.getByRole('button', { name: '重新审查' }).click()
      const confirmation = page.getByRole('button', { name: '确认重新审查', exact: true })
      if (await confirmation.count()) await confirmation.click()
      await page.getByRole('heading', { name: '六维评分', exact: true }).waitFor({ timeout: 18000 })
      await page.getByText(/对应版本：V2/).waitFor()
      await page.screenshot({ path: path.join(output, 'resume-version-review.png') })
    })
    await check('B04 assistant edits, confirmation and refresh', async () => {
      await page.goto(origin + '/chat')
      const card = await ask(page, '生成一周学习计划')
      const step = card.locator('ol.workflow-steps > li').first()
      const title = step.getByRole('textbox').first()
      await title.fill('浏览器确认计划')
      await step.getByRole('button', { name: '确认并执行', exact: true }).click()
      await step.getByText('已执行', { exact: true }).waitFor()
      await page.reload()
      await page.getByRole('region', { name: '助手任务编排' }).getByText('已执行', { exact: true }).first().waitFor()
      await page.screenshot({ path: path.join(output, 'assistant-execution.png') })
      await page.goto(origin + '/learning')
      await page.getByText('浏览器确认计划', { exact: true }).waitFor()
    })
    await check('B05 teacher browser does not show student write workflow', async () => {
      const teacher = await login(browser, 'teacher', { width: 390, height: 820 })
      try {
        await teacher.page.goto(origin + '/chat')
        await teacher.page.getByRole('heading', { name: 'AI 助手', exact: true }).waitFor()
        assert.equal(await teacher.page.getByRole('region', { name: '助手任务编排' }).count(), 0)
        await teacher.page.screenshot({ path: path.join(output, 'teacher-mobile.png') })
      } finally {
        await teacher.context.close()
      }
    })
    await check('B06 plan due date survives reopening edit dialog', async () => {
      await page.goto(origin + '/learning')
      await page.getByRole('button', { name: '新建计划', exact: true }).click()
      const planDialog = page.getByRole('dialog', { name: '新建学习计划' })
      await planDialog.getByRole('textbox', { name: '计划标题' }).fill('浏览器截止日期计划')
      await planDialog.getByPlaceholder('例如：复习 Python 装饰器').fill('浏览器截止日期任务')
      await planDialog.getByRole('button', { name: '创建计划', exact: true }).click()
      const plan = page.locator('.plan-card').filter({ hasText: '浏览器截止日期计划' })
      await plan.getByRole('button', { name: '编辑任务', exact: true }).click()
      const task = plan.locator('.task-row').filter({ hasText: '浏览器截止日期任务' })
      await task.getByRole('button', { name: '编辑', exact: true }).click()
      const edit = page.getByRole('dialog', { name: '编辑学习任务' })
      const date = edit.getByPlaceholder('选择日期')
      await date.fill('2026-12-30')
      await date.press('Enter')
      await edit.getByRole('button', { name: '保存任务', exact: true }).click()
      await edit.waitFor({ state: 'hidden' })
      await page.reload()
      await plan.getByRole('button', { name: '编辑任务', exact: true }).click()
      await task.getByRole('button', { name: '编辑', exact: true }).click()
      assert.equal(await date.inputValue(), '2026-12-30')
      await edit.getByRole('button', { name: '取消', exact: true }).click()
    })
    await check('B07 launch interview using reviewed second version', async () => {
      await page.goto(origin + '/interview')
      await page.getByPlaceholder('例如：Java 后端开发工程师').fill('测试工程师')
      await page.getByRole('combobox', { name: '简历版本（可选）' }).selectOption(editedVersionId)
      const created = page.waitForResponse(response => response.url().endsWith('/api/v1/interview/sessions')
        && response.request().method() === 'POST')
      await page.getByRole('button', { name: '开始面试', exact: true }).click()
      const result = await created
      assert.equal(result.status(), 201)
      assert.equal((await result.json()).resume_version_id, editedVersionId)
      await page.waitForURL(/\/interview\/[0-9a-f-]+/)
      await page.getByText('你好，请简单介绍你的事务项目经历。', { exact: true }).waitFor()
      await page.goto(origin + '/resume')
      const versions = page.locator('.version-list article')
      await versions.filter({ hasText: '浏览器验收修改版' }).getByText('关联面试：1', { exact: true }).waitFor()
      await versions.filter({ hasText: /^V1/ }).getByText('关联面试：0', { exact: true }).waitFor()
    })
    await check('B08 first visit to QA receives exam question and keeps it across navigation', async () => {
      await page.goto(`${origin}/exam/${fixture.submission}`)
      const weak = page.getByRole('listitem').filter({ hasText: '事务一致性' }).first()
      await weak.getByRole('button', { name: '继续学习' }).click()
      const input = page.getByRole('textbox', { name: '输入课程问题' })
      await input.waitFor()
      assert.match(await input.inputValue(), /事务一致性/)
      await page.locator('.chat-scope-toggle').click()
      await page.getByRole('combobox', { name: '课程', exact: true }).waitFor()
      await page.locator('.sidebar-aside a[href="/chat"]').click()
      await page.getByRole('textbox', { name: '输入需求' }).fill('学生独立草稿')
      await page.locator('.sidebar-aside a[href="/qa"]').click()
      assert.match(await input.inputValue(), /事务一致性/)
    })
    await check('B09 teacher guard and role change in the same tab', async () => {
      await page.goto(origin + '/teacher/exams')
      await page.waitForURL('**/dashboard')
      await page.getByRole('textbox', { name: '输入问题', exact: true }).waitFor()
      const nav = page.locator('.sidebar-aside')
      const open = name => nav.getByRole('link', { name, exact: true }).click()
      assert.equal(await nav.locator('a[href^="/teacher/"]').count(), 0)
      await open('AI 助手')
      const draft = page.getByRole('textbox', { name: '输入需求' })
      await draft.fill('学生独立草稿')
      await open('首页')
      await open('AI 助手')
      assert.equal(await draft.inputValue(), '学生独立草稿')
      await page.locator('.account-button').click()
      await page.getByText('退出登录', { exact: true }).click()
      await signIn(page, 'teacher')
      await page.getByRole('heading', { name: '教师工作台' }).waitFor()
      assert.equal(await nav.locator('a[href="/resume"]').count(), 0)
      await open('AI 助手')
      const teacherInput = page.getByRole('textbox', { name: '输入教学问题' })
      assert.equal(await teacherInput.inputValue(), '')
      await teacherInput.fill('教师独立草稿')
      for (const target of ['AI 助手', '课程问答']) {
        if (target === '课程问答') await open(target)
        await page.locator('.chat-scope-toggle').click()
        await page.getByRole('textbox', { name: '课程 ID', exact: true }).waitFor()
      }
      await open('AI 助手')
      assert.equal(await teacherInput.inputValue(), '教师独立草稿')
      await open('分享试卷')
      await page.waitForURL('**/teacher/exam-review?share=1')
      assert.equal((await nav.locator('a[aria-current="page"].active').innerText()).trim(), '分享试卷')
      await open('复核与发布成绩')
      await page.waitForURL('**/teacher/exam-review')
      assert.equal((await nav.locator('a[aria-current="page"].active').innerText()).trim(), '复核与发布成绩')
    })
    await check('B10 teacher paper action uses the saved turn and opens the editor', async () => {
      const teacher = await login(browser, 'teacher', { width: 1280, height: 900 })
      try {
        const tab = teacher.page
        tab.setDefaultTimeout(7500)
        const id = randomUUID()
        const paper = { id, title: '助手草稿', revision: 1, is_active: false,
          authoring_draft: { title: '助手草稿', description: '', questions: [] } }
        await tab.route('**/api/v1/chat/history?*', route => route.fulfill({ json: { messages: [
          { role: 'assistant', content: '试卷内容', meta: { paper_turn_id: '123' } },
        ] } }))
        await tab.route('**/api/v1/exam/management/from-chat/123', route => route.fulfill({ json: paper }))
        await tab.route('**/api/v1/exam/management/' + id, route => route.fulfill({ json: paper }))
        await tab.locator('.sidebar-aside a[href="/chat"]').click()
        const saving = tab.waitForRequest(req => req.method() === 'POST' && req.url().endsWith('/management/from-chat/123'))
        await tab.getByRole('button', { name: '保存为试卷草稿' }).click()
        await saving
        await tab.waitForURL('**/teacher/exams?paper=' + id)
        assert.equal(await tab.getByLabel('试卷名称').inputValue(), paper.title)
      } finally {
        await teacher.context.close()
      }
    })
    await check('B11 legacy learning URL redirects teachers without loading student progress', async () => {
      const tab = await browser.newPage()
      tab.setDefaultTimeout(9000)
      const learningRequests = []
      tab.on('request', request => {
        if (request.url().includes('/api/v1/learning/')) learningRequests.push(request.url())
      })
      try {
        await tab.goto(origin + '/learning')
        await tab.waitForURL('**/login?next=learning')
        await signIn(tab, 'teacher', '**/teacher/classes')
        await tab.getByRole('heading', { name: '班级学情', exact: true }).waitFor()
        assert.equal(await tab.locator('.sidebar-aside a[href="/learning"]').count(), 0)
        await tab.goto(origin + '/courses')
        await tab.getByText('查看课程内容', { exact: true }).first().waitFor()
        assert.equal(await tab.locator('.chapter-progress').count(), 0)
        await tab.goto(origin + '/learning')
        await tab.waitForURL('**/teacher/classes')
        assert.deepEqual(learningRequests, [])
      } finally {
        await tab.context().close()
      }
    })
    console.log(`Browser totals: ${groups - failures} passed, ${failures} failed`)
    process.exitCode = failures ? 1 : 0
  } finally {
    if (context) await context.close()
    if (browser) await browser.close()
    if (backend.exitCode === null) {
      backend.kill()
      await new Promise(resolve => backend.once('close', resolve))
    }
    server.closeAllConnections()
    server.close()
  }
}

run().catch(error => { console.error(error); process.exitCode = 1 })
