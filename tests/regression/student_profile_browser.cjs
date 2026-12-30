// Real browser check for the student profile against the isolated fixture app.
const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const { randomUUID } = require('node:crypto')
const { createReadStream, existsSync, mkdirSync, statSync } = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { chromium } = require(process.env.EDU_PLAYWRIGHT_PACKAGE || 'playwright')

const backendPort = 8119
const sitePort = 5184
const origin = `http://127.0.0.1:${sitePort}`
const dist = path.resolve(process.env.EDU_TEST_DIST || 'frontend/.profile-build-20261229')
const output = process.env.EDU_STUDENT_PROFILE_ARTIFACTS
  || path.resolve('.local-run', `student-profile-browser-${Date.now()}`)
const prefix = `profile-ui-${randomUUID().replaceAll('-', '').slice(0, 8)}`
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
    }, reply => {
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
  for (let attempt = 0; attempt < 70; attempt += 1) {
    if (process.exitCode !== null) throw Error('isolated fixture exited')
    try {
      const response = await fetch(origin + '/fixture/ready', { signal: AbortSignal.timeout(1000) })
      if (response.ok) return response.json()
    } catch {}
    await new Promise(resolve => setTimeout(resolve, 500))
  }
  throw Error('isolated fixture did not start')
}

async function signIn(page, role) {
  await page.getByPlaceholder('请输入用户名或邮箱').fill(`${prefix}-${role}`)
  await page.locator('input[type=password]').fill(password)
  await page.locator('button[type=submit]').click()
  await page.waitForURL('**/dashboard')
}

async function login(browser, role, viewport) {
  const context = await browser.newContext({ viewport })
  await context.route('**/*', route => route.request().url().startsWith(origin) ? route.continue() : route.abort())
  const page = await context.newPage()
  await page.goto(origin + '/login')
  await signIn(page, role)
  return { context, page }
}

async function run() {
  assert.ok(existsSync(path.join(dist, 'index.html')), 'profile build is missing')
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
  const results = []
  try {
    await waitForFixture(backend)
    browser = await chromium.launch({ executablePath: process.env.EDU_CHROMIUM_EXECUTABLE, headless: true })

    const student = await login(browser, 'student', { width: 1280, height: 900 })
    const page = student.page
    page.setDefaultTimeout(7500)
    await page.getByRole('button', { name: /账户菜单/ }).click()
    await page.getByText('个人中心', { exact: true }).click()
    await page.getByRole('heading', { name: '个人中心', exact: true }).waitFor()
    assert.match(await page.getByText('全部选填，仅本人可见，当前不会发送给 AI。').textContent(), /不会发送给 AI/)
    results.push('student entry and privacy notice')

    await page.getByLabel('昵称', { exact: true }).fill('浏览器学生')
    await page.getByLabel('学校', { exact: true }).fill('隔离示例大学')
    await page.getByLabel('学历', { exact: true }).selectOption({ label: '本科' })
    await page.getByLabel('专业', { exact: true }).fill('软件工程')
    await page.getByLabel('入学年份', { exact: true }).fill('2026')
    await page.getByLabel('毕业届别', { exact: true }).fill('2030')
    await page.getByLabel('兴趣方向', { exact: true }).fill('检索增强生成')
    await page.getByLabel('学习目标', { exact: true }).fill('完成个人学习画像基础资料')
    await page.getByLabel('意向岗位', { exact: true }).fill('AI 应用工程师')
    await page.getByRole('button', { name: '保存修改', exact: true }).click()
    await page.getByRole('status').filter({ hasText: '已保存' }).waitFor()
    await page.reload()
    assert.equal(await page.getByLabel('昵称', { exact: true }).inputValue(), '浏览器学生')
    assert.equal(await page.getByLabel('毕业届别', { exact: true }).inputValue(), '2030')
    results.push('save and reload persistence')

    await page.getByLabel('昵称', { exact: true }).fill('')
    await page.getByLabel('学校', { exact: true }).fill('')
    await page.getByRole('button', { name: '保存修改', exact: true }).click()
    await page.getByRole('status').filter({ hasText: '已保存' }).waitFor()
    await page.reload()
    assert.equal(await page.getByLabel('昵称', { exact: true }).inputValue(), '')
    assert.equal(await page.getByLabel('学校', { exact: true }).inputValue(), '')
    assert.equal(await page.getByLabel('专业', { exact: true }).inputValue(), '软件工程')
    results.push('partial clear keeps other fields')

    const mobile = await login(browser, 'student', { width: 390, height: 820 })
    await mobile.page.goto(origin + '/profile')
    await mobile.page.getByRole('heading', { name: '个人中心', exact: true }).waitFor()
    assert.equal(await mobile.page.locator('body').evaluate(node => node.scrollWidth <= 390), true)
    const mobileFields = mobile.page.locator('.profile-field')
    const firstBox = await mobileFields.nth(0).boundingBox()
    const secondBox = await mobileFields.nth(1).boundingBox()
    assert.ok(firstBox && secondBox && secondBox.y > firstBox.y && Math.abs(secondBox.x - firstBox.x) < 2)
    assert.equal(await mobile.page.getByLabel('昵称', { exact: true }).isVisible(), true)
    await mobile.context.close()
    results.push('mobile single-column layout')

    const peer = await login(browser, 'peer', { width: 1280, height: 900 })
    await peer.page.goto(origin + '/profile')
    await peer.page.getByRole('heading', { name: '个人中心', exact: true }).waitFor()
    assert.equal(await peer.page.getByLabel('昵称', { exact: true }).inputValue(), '')
    assert.equal(await peer.page.getByLabel('专业', { exact: true }).inputValue(), '')
    await peer.context.close()
    results.push('peer isolation')

    const teacher = await login(browser, 'teacher', { width: 1280, height: 900 })
    await teacher.page.goto(origin + '/profile')
    await teacher.page.waitForURL('**/dashboard')
    await teacher.context.close()
    results.push('teacher route guard')

    const visitor = await browser.newPage({ viewport: { width: 1280, height: 900 } })
    await visitor.goto(origin + '/profile')
    await visitor.waitForURL('**/login?next=profile')
    await visitor.close()
    results.push('visitor login redirect')

    await page.screenshot({ path: path.join(output, 'student-profile-browser.png'), fullPage: true })
    console.log(`Browser totals: ${results.length} passed, 0 failed`)
    for (const result of results) console.log(`PASS ${result}`)
  } finally {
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
