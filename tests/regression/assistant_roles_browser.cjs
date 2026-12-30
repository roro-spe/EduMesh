// Run from the project root on the local isolated QA environment.
const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const { randomUUID } = require('node:crypto')
const { createReadStream, existsSync, mkdtempSync, statSync } = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { chromium } = require(process.env.EDU_PLAYWRIGHT_PACKAGE || 'playwright')

const site = 'http://127.0.0.1:5173'
const api = 'http://127.0.0.1:8019'
const prefix = 'assistant-' + randomUUID().slice(0, 8)
const password = randomUUID()
const dist = path.resolve(process.env.EDU_TEST_DIST || 'frontend/.assistant-role-build')
const artifactRoot = process.env.EDU_ASSISTANT_ARTIFACTS
const consoleIssues = []
let checks = 0
let artifact

function pass(name) {
  checks++
  console.log('PASS', name)
}

async function ready(process) {
  for (let attempt = 0; attempt < 60; attempt++) {
    if (process.exitCode !== null) throw new Error('Isolated backend exited')
    try {
      const response = await fetch(api + '/health', { signal: AbortSignal.timeout(1000) })
      if (response.ok) return
    } catch {}
    await new Promise(resolve => setTimeout(resolve, 1000))
  }
  throw new Error('Isolated backend did not start')
}

function serve(req, res) {
  const url = new URL(req.url, site)
  const candidate = path.resolve(dist, '.' + decodeURIComponent(url.pathname))
  if (candidate !== dist && !candidate.startsWith(dist + path.sep)) {
    res.writeHead(404).end()
    return
  }
  const file = existsSync(candidate) && statSync(candidate).isFile() ? candidate : path.join(dist, 'index.html')
  const contentTypes = { '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.html': 'text/html; charset=utf-8' }
  res.setHeader('content-type', contentTypes[path.extname(file)] || 'application/octet-stream')
  createReadStream(file).pipe(res)
}

function events(body) {
  return body.split(/\r?\n/).filter(line => line.startsWith('data: ')).map(line => JSON.parse(line.slice(6)))
}

async function apiLogin(role) {
  const response = await fetch(api + '/api/v1/auth/login', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ username: prefix + '-' + role, password }),
  })
  assert.equal(response.status, 200)
  return (await response.json()).access_token
}

function request(token, endpoint, payload) {
  return fetch(api + '/api/v1/chat' + endpoint, {
    method: payload ? 'POST' : 'GET',
    headers: { authorization: 'Bearer ' + token, 'content-type': 'application/json' },
    body: payload && JSON.stringify(payload),
  })
}

async function turn(token, message, extra = {}) {
  const payload = { session_id: 'role-regression', request_id: randomUUID(), message, ...extra }
  const response = await request(token, '/stream', payload)
  assert.equal(response.status, 200, 'Streaming endpoint returned an HTTP error')
  const parts = events(await response.text())
  assert.equal(parts.at(-1)?.type, 'done', JSON.stringify(parts.at(-1)))
  return { payload, content: parts.filter(item => item.type === 'token').map(item => item.content).join(''), parts }
}

async function apiChecks() {
  const student = await apiLogin('student')
  const peer = await apiLogin('peer')
  const teacher = await apiLogin('teacher')
  const outside = await apiLogin('outside-teacher')
  const studentScore = await turn(student, '查询我的最近考试成绩')
  assert.match(studentScore.content, /15 \/ 20/)
  assert.doesNotMatch(studentScore.content, /未发布专用记录|外租户专用记录|8 \/ 20/)
  assert.match((await turn(peer, '查询我的最近考试成绩')).content, /8 \/ 20/)
  assert.match((await turn(student, '我上次隔离测试 Java 小测考了多少分')).content, /15 \/ 20/)
  assert.match((await turn(student, '我上次未发布专用记录考了多少分')).content, /没有找到/)
  pass('student owner and published-only exam selection')
  assert.match((await turn(student, '分析我的错题')).content, /事务隔离/)
  assert.match((await turn(student, '生成一周复习计划')).content, /7 天复习计划草稿[\s\S]*事务隔离/)
  const resume = await turn(student, '查看我的简历报告')
  assert.match(resume.content, /写明实习成果的衡量指标/)
  assert.doesNotMatch(resume.content, /另一学生/)
  assert.match((await turn(student, '复盘我的模拟面试')).content, /78[\s\S]*事务传播/)
  pass('student weak points, plan, resume and interview')
  const teacherScores = await turn(teacher, '考试学情分析：隔离测试 Java 小测')
  assert.match(teacherScores.content, /57\.5%/)
  assert.match(teacherScores.content, /50\.0%/)
  assert.doesNotMatch(teacherScores.content, /外租户|未发布专用记录/)
  assert.match((await turn(outside, '考试学情分析')).content, /外租户专用记录/)
  assert.match((await turn(teacher, '考试学情分析：外租户专用记录')).content, /没有符合条件/)
  assert.match((await turn(teacher, '查看待复核答卷')).content, /未发布专用记录/)
  const pending = await turn(teacher, '查看待补充问题')
  assert.match(pending.content, /如何演示隔离级别/)
  assert.doesNotMatch(pending.content, /外租户/)
  pass('teacher tenant isolation, score distribution and queues')
  const blocked = [
    await request(student, '/stream', teacherScores.payload),
    await request(teacher, '/stream', studentScore.payload),
  ]
  for (const result of blocked) assert.equal(result.status, 403)
  const replay = await request(student, '/stream', studentScore.payload)
  assert.match(await replay.text(), /15 \/ 20/)
  const history = await request(student, '/history?session_id=role-regression')
  const historyItems = (await history.json()).messages
  assert.equal(historyItems.filter(item => item.content === studentScore.content).length, 1)
  const blockedHistory = await request(outside, '/history?session_id=role-regression')
  assert.doesNotMatch(await blockedHistory.text(), /隔离测试 Java 小测/)
  const publish = await turn(teacher, '帮我发布成绩')
  assert.equal(publish.parts.find(item => item.type === 'guidance').action_url, '/teacher/exam-review')
  assert.match((await turn(teacher, '查看待复核答卷')).content, /未发布专用记录/)
  pass('cross-role denial, history and replay, publish requires the review screen')
}

async function login(browser, role, viewport) {
  const ctx = await browser.newContext({ viewport })
  const page = await ctx.newPage()
  page.setDefaultTimeout(15000)
  page.on('pageerror', error => consoleIssues.push(error.message))
  await page.route('**/*', async route => {
    const url = new URL(route.request().url())
    if (url.origin === site) return route.continue()
    if (url.origin === 'http://localhost:8000' && url.pathname.startsWith('/api/v1/')) {
      return route.continue({ url: api + url.pathname + url.search })
    }
    consoleIssues.push('Unexpected request to ' + url.origin)
    return route.abort()
  })
  await page.goto(site + '/login')
  await page.getByPlaceholder('请输入用户名或邮箱').fill(prefix + '-' + role)
  await page.getByPlaceholder('请输入密码').fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await page.waitForURL('**/dashboard')
  const mobileMenu = page.getByRole('button', { name: '打开导航菜单' })
  if (await mobileMenu.isVisible()) await mobileMenu.click()
  await page.getByRole('link', { name: 'AI 助手', exact: true }).click()
  await page.waitForURL('**/chat')
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  return { ctx, page }
}

async function send(page, message) {
  const composer = page.locator('.composer textarea')
  const completed = page.locator('.chat-bubble.assistant .copy-answer')
  const previous = await completed.count()
  await composer.fill(message)
  const response = page.waitForResponse(res => res.url().endsWith('/api/v1/chat/stream'), { timeout: 30000 })
  await composer.press('Enter')
  const res = await response
  assert.equal(res.status(), 200)
  await completed.nth(previous).waitFor({ timeout: 120000 })
  const reply = page.locator('.chat-bubble.assistant').last()
  assert.equal(await reply.getByText('未完整生成', { exact: true }).count(), 0)
  return reply
}

async function browserChecks(browser) {
  const student = await login(browser, 'student', { width: 1280, height: 800 })
  try {
    const { page } = student
    const sidebar = page.locator('.sidebar-aside')
    const assistantInput = page.getByRole('textbox', { name: '输入需求' })
    const qaInput = page.getByRole('textbox', { name: '输入课程问题' })
    await assistantInput.fill('首页往返的助手草稿')
    for (let attempt = 0; attempt < 3; attempt++) {
      await sidebar.getByRole('link', { name: '首页', exact: true }).click()
      await page.getByRole('textbox', { name: '输入问题', exact: true }).waitFor()
      await sidebar.getByRole('link', { name: 'AI 助手', exact: true }).click()
      await assistantInput.waitFor()
      assert.equal(await assistantInput.inputValue(), '首页往返的助手草稿')
    }
    await sidebar.getByRole('link', { name: '课程问答', exact: true }).click()
    await qaInput.fill('课程问答往返草稿')
    await sidebar.getByRole('link', { name: 'AI 助手', exact: true }).click()
    assert.equal(await assistantInput.inputValue(), '首页往返的助手草稿')
    await page.goBack()
    assert.equal(await qaInput.inputValue(), '课程问答往返草稿')
    await qaInput.fill('')
    await page.goForward()
    await assistantInput.fill('')
    pass('same-tab home, assistant and course QA navigation preserve both cached drafts')
    await page.getByRole('button', { name: '查询我的最近考试成绩', exact: true }).click()
    const question = page.locator('.composer textarea')
    assert.equal(await question.inputValue(), '查询我的最近考试成绩')
    await send(page, await question.inputValue())
    await page.getByText('15 / 20', { exact: true }).waitFor()
    await send(page, '生成一周复习计划')
    await page.getByRole('heading', { name: '7 天复习计划草稿' }).waitFor()
    await page.reload()
    await page.getByRole('heading', { name: '7 天复习计划草稿' }).scrollIntoViewIfNeeded()
    await page.screenshot({ path: path.join(artifact, 'student.png') })
    pass('browser student prompts, personal score, plan and refresh')
  } finally {
    await student.ctx.close()
  }
  const teacher = await login(browser, 'teacher', { width: 360, height: 780 })
  try {
    const { page } = teacher
    await page.getByRole('button', { name: '考试学情分析', exact: true }).waitFor()
    assert.equal(await page.getByRole('button', { name: '查询我的最近考试成绩', exact: true }).count(), 0)
    await send(page, '查看待补充问题')
    await page.getByRole('link', { name: '打开知识补充' }).waitFor()
    await send(page, '考试学情分析')
    await page.getByText('57.5%', { exact: true }).waitFor()
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 360)
    await page.screenshot({ path: path.join(artifact, 'teacher-mobile.png') })
    pass('browser teacher prompts, knowledge link, analytics and 360px layout')
    await page.getByRole('combobox', { name: '回答模型' }).selectOption('local-qwen')
    for (const subject of ['生成教案草稿：Python 列表，内容不超过 150 字', '生成试卷草稿：Python 列表，3 道简短题目，内容不超过 150 字']) {
      const reply = await send(page, subject)
      await reply.getByText('本地 Qwen', { exact: true }).waitFor()
      await reply.getByText('任务草稿', { exact: true }).waitFor()
      assert.ok((await reply.locator('.md-content').innerText()).trim())
    }
    await page.getByText('任务草稿', { exact: true }).last().waitFor()
    pass('browser lesson and quiz drafts with actual local Qwen')
  } finally {
    await teacher.ctx.close()
  }
  assert.deepEqual(consoleIssues, [])
  pass('browser no unhandled errors or outbound traffic')
}

async function run({ testApi = apiChecks, testBrowser = browserChecks } = {}) {
  assert.ok(artifactRoot && existsSync(artifactRoot), 'Set EDU_ASSISTANT_ARTIFACTS to an existing output directory')
  artifact = mkdtempSync(path.join(artifactRoot, 'browser-'))
  console.log('Evidence:', artifact)
  const server = http.createServer(serve)
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(5173, '127.0.0.1', resolve)
  })
  const backend = spawn(path.resolve('.venv/Scripts/python.exe'), ['-B', '-m', 'tests.regression.assistant_role_fixture'], {
    windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
    env: { ...process.env, PYTHONUTF8: '1', EDU_ASSISTANT_TEST_USER_PREFIX: prefix, EDU_ASSISTANT_TEST_PASSWORD: password },
  })
  backend.stderr.pipe(process.stderr)
  let browser
  try {
    await ready(backend)
    await testApi()
    browser = await chromium.launch({ executablePath: process.env.EDU_CHROMIUM_EXECUTABLE, headless: true })
    await testBrowser(browser, artifact)
    console.log(`PASS ${checks} groups`)
  } finally {
    if (browser) await browser.close()
    // Only terminate the isolated backend on the known port, never the main services.
    if (process.platform === 'win32' && backend.exitCode === null) {
      const kill = spawn('taskkill.exe', ['/PID', String(backend.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
      await new Promise(resolve => kill.once('close', resolve))
    } else if (backend.exitCode === null) backend.kill()
    server.closeAllConnections?.()
    await new Promise(resolve => server.close(resolve))
  }
}

module.exports = { run, apiLogin, turn, login, send, pass, consoleIssues }
if (require.main === module) {
  run().catch(error => {
    console.error(error.message)
    process.exitCode = 1
  })
}
