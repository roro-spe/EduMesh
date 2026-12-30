// Run from the project root with an isolated build whose VITE_API_BASE_URL is http://127.0.0.1:5183.
const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const { randomUUID } = require('node:crypto')
const { createReadStream, existsSync, mkdirSync, statSync } = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { chromium } = require(process.env.EDU_PLAYWRIGHT_PACKAGE || 'playwright')

const site = 'http://127.0.0.1:5183'
const backendPort = 8119
const prefix = `teacher-loop-${randomUUID().replaceAll('-', '').slice(0, 12)}`
const password = randomUUID()
const dist = path.resolve(process.env.EDU_TEST_DIST || 'frontend/dist')
const output = process.env.EDU_TEACHER_LOOP_ARTIFACTS
const mime = { '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.html': 'text/html; charset=utf-8' }

function serve(req, res) {
  const url = new URL(req.url, site)
  if (/^\/(api|fixture)\//.test(url.pathname)) {
    const proxy = http.request({
      hostname: '127.0.0.1', port: backendPort, method: req.method, path: req.url, headers: req.headers,
    }, reply => { res.writeHead(reply.statusCode, reply.headers); reply.pipe(res) })
    proxy.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end() })
    req.pipe(proxy)
    return
  }
  const target = path.resolve(dist, '.' + decodeURIComponent(url.pathname))
  if (!target.startsWith(dist + path.sep) && target !== dist) { res.writeHead(404).end(); return }
  const file = existsSync(target) && statSync(target).isFile() ? target : path.join(dist, 'index.html')
  res.setHeader('content-type', mime[path.extname(file)] || 'application/octet-stream')
  createReadStream(file).pipe(res)
}

async function ready(backend) {
  for (let attempt = 0; attempt < 70; attempt++) {
    if (backend.exitCode !== null) throw Error('Isolated backend exited')
    try {
      if ((await fetch(site + '/fixture/ready', { signal: AbortSignal.timeout(750) })).ok) return
    } catch {}
    await new Promise(resolve => setTimeout(resolve, 400))
  }
  throw Error('Isolated backend did not start')
}

async function login(browser, who, destination) {
  const context = await browser.newContext()
  await context.route('**/*', route => route.request().url().startsWith(site + '/') ? route.continue() : route.abort())
  const page = await context.newPage()
  page.setDefaultTimeout(12000)
  await page.goto(site + destination)
  await page.getByPlaceholder('请输入用户名或邮箱').fill(`${prefix}-${who}`)
  await page.getByPlaceholder('请输入密码').fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await page.waitForURL(site + destination)
  return page
}

function responseFor(page, method, suffix) {
  return page.waitForResponse(r => r.url().endsWith(suffix) && r.request().method() === method)
}

async function run() {
  assert.ok(output && existsSync(path.join(dist, 'index.html')), 'Set artifact path and build the frontend first')
  mkdirSync(output, { recursive: true })
  const server = http.createServer(serve)
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(5183, '127.0.0.1', resolve)
  })
  const backend = spawn(path.resolve('.venv/Scripts/python.exe'), ['-B', '-m', 'tests.regression.verify_teacher_loop'], {
    windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'],
    env: { ...process.env, PYTHONUTF8: '1', EDU_TEACHER_LOOP_BROWSER: '1',
      EDU_CLOSED_LOOP_PREFIX: prefix, EDU_CLOSED_LOOP_PASSWORD: password },
  })
  backend.stderr.pipe(process.stderr)
  let browser, teacher, student
  try {
    await ready(backend)
    browser = await chromium.launch({ executablePath: process.env.EDU_CHROMIUM_EXECUTABLE, headless: true })
    teacher = await login(browser, 'teacher', '/dashboard')
    await teacher.getByRole('link', { name: '班级学情' }).click()
    await teacher.getByLabel('班级名称').fill('浏览器验收班级')
    const coursePicker = teacher.getByRole('group', { name: '课程（可多选）' }).getByRole('button', { name: 'qa-closed-loop-course' })
    await coursePicker.click()
    const firstCreated = responseFor(teacher, 'POST', '/teaching/classes')
    await teacher.getByRole('button', { name: '创建班级', exact: true }).click()
    const firstResponse = await firstCreated
    assert.equal(firstResponse.status(), 201)
    const firstClass = await firstResponse.json()
    const copyInvite = teacher.getByRole('button', { name: '复制邀请链接' })
    await copyInvite.waitFor()
    const invite = await copyInvite.isDisabled() ? new URL('/join-class/' + firstClass.id, teacher.url()).href
      : await teacher.getByLabel('学生邀请链接').inputValue()
    await teacher.getByRole('button', { name: '新建班级', exact: true }).click()
    await teacher.getByLabel('班级名称').fill('浏览器第二个班级')
    await coursePicker.click()
    const secondCreated = responseFor(teacher, 'POST', '/teaching/classes')
    await teacher.getByRole('button', { name: '创建班级', exact: true }).click()
    const secondResponse = await secondCreated
    assert.equal(secondResponse.status(), 201)
    const secondClass = await secondResponse.json()
    assert.notEqual(secondClass.id, firstClass.id)
    const currentClass = teacher.getByLabel('当前班级', { exact: true })
    await teacher.waitForURL(url => url.searchParams.get('class_id') === secondClass.id)
    await currentClass.selectOption(firstClass.id)
    await teacher.waitForURL(url => url.searchParams.get('class_id') === firstClass.id)
    console.log('PASS teacher can create a second classroom and return to the first')

    student = await login(browser, 'student', new URL(invite).pathname)
    const peer = await login(browser, 'peer', new URL(invite).pathname)
    for (const page of [student, peer]) {
      await page.getByRole('button', { name: '确认加入班级' }).click()
      await page.getByText('你已加入此班级。', { exact: true }).waitFor()
    }
    await teacher.reload()
    await teacher.getByRole('heading', { name: '已加入学生 · 2 人' }).waitFor()
    const teacherClassUrl = teacher.url()
    console.log('PASS classroom creation and invite login round trip')

    await teacher.getByRole('link', { name: '去试卷管理' }).click()
    await teacher.getByRole('button', { name: '新建试卷' }).click()
    await teacher.getByLabel('试卷名称').fill('班级浏览器小测')
    await teacher.getByRole('button', { name: '添加题目' }).click()
    await teacher.getByLabel('题型').selectOption('single_choice')
    await teacher.getByLabel('知识点', { exact: true }).fill('事务一致性')
    await teacher.getByLabel('题干', { exact: true }).fill('事务失败时如何处理？')
    await teacher.getByRole('textbox', { name: '选项 A', exact: true }).fill('继续执行')
    await teacher.getByRole('textbox', { name: '选项 B', exact: true }).fill('回滚')
    await teacher.getByRole('radio', { name: '选项 B 为正确答案' }).check()
    await teacher.getByRole('button', { name: '保存草稿' }).click()
    await teacher.getByText('草稿已保存。', { exact: true }).waitFor()
    await teacher.getByLabel('发布对象').selectOption({ label: '浏览器验收班级 · 2 人已加入' })
    const publicationCourse = teacher.getByLabel('所属课程', { exact: true })
    await publicationCourse.waitFor()
    assert.equal(await publicationCourse.inputValue(), 'qa-closed-loop-course')
    await teacher.getByRole('button', { name: '确认发布', exact: true }).click()
    await teacher.getByText(/发布时将锁定应交名单/).waitFor()
    const publishing = teacher.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith('/publish'))
    await teacher.getByRole('button', { name: '发布试卷', exact: true }).click()
    const published = await publishing
    assert.equal(published.status(), 200)
    const paper = await published.json()
    assert.equal(paper.course_id, 'qa-closed-loop-course')
    await teacher.getByRole('link', { name: '查看班级学情' }).click()
    await teacher.getByText('已发布成绩', { exact: true }).waitFor()
    assert.deepEqual(await teacher.locator('.counts dd').allTextContents(), ['2', '0', '2', '0'])
    console.log('PASS targeted publish and frozen expected roster')

    const docx = Buffer.from(await (await fetch(site + '/fixture/answer.docx')).arrayBuffer())
    await student.goto(site + `/exam?exam_id=${paper.id}`)
    await student.locator('input[type=file]').setInputFiles({ name: 'answer.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: docx })
    const uploading = responseFor(student, 'POST', '/exam/submit')
    await student.getByRole('button', { name: '提交答卷', exact: true }).click()
    const uploaded = await uploading
    assert.equal(uploaded.status(), 202)
    const submission = await uploaded.json()
    await teacher.goto(site + '/teacher/exam-review')
    const row = teacher.getByRole('row').filter({ hasText: `${prefix}-student` }).filter({ hasText: '班级浏览器小测' })
    for (let n = 0; n < 25 && await row.count() === 0; n++) {
      await teacher.getByRole('button', { name: '刷新待复核列表' }).click()
      await new Promise(resolve => setTimeout(resolve, 250))
    }
    await row.getByRole('button', { name: '审阅', exact: true }).click()
    await teacher.getByRole('button', { name: '确认发布', exact: true }).click()
    const publishingScore = responseFor(teacher, 'POST', `/exam/submissions/${submission.submission_id}/confirm`)
    const approval = teacher.getByRole('dialog', { name: '确认发布成绩' })
    await approval.getByRole('button', { name: '确认发布', exact: true }).click()
    assert.equal((await publishingScore).status(), 200)
    await teacher.goto(teacherClassUrl)
    await teacher.getByText('事务一致性', { exact: true }).waitFor()
    assert.deepEqual(await teacher.locator('.counts dd').allTextContents(), ['2', '1', '1', '1'])
    console.log('PASS Word submission, teacher confirmation and published weak-point report')

    await teacher.getByRole('button', { name: '布置补学与复测', exact: true }).click()
    await teacher.getByRole('button', { name: '确认布置', exact: true }).click()
    await teacher.getByRole('heading', { name: '教师布置的补学结果' }).waitFor()
    await student.goto(site + '/learning')
    const task = student.locator('article').filter({ hasText: '教师补学 · 事务一致性' })
    await task.getByRole('button', { name: '标记完成', exact: true }).click()
    await task.getByRole('button', { name: '生成复测草稿', exact: true }).click()
    const dialog = student.getByRole('dialog')
    await dialog.getByRole('button', { name: '确认创建并开始', exact: true }).click()
    await dialog.getByPlaceholder('填写你的答案').fill('B')
    await dialog.getByRole('button', { name: '提交作答', exact: true }).click()
    await dialog.getByText(/提高 5 分/).waitFor()
    await teacher.reload()
    await teacher.getByRole('cell', { name: '+100.0 个百分点' }).waitFor()
    await teacher.screenshot({ path: path.join(output, 'teacher-report.png'), fullPage: true })
    await student.screenshot({ path: path.join(output, 'student-retest.png'), fullPage: true })
    console.log('PASS teacher action, student retest, and teacher compares results')

    await teacher.goto(site + '/teacher/courses')
    await teacher.getByRole('button', { name: '新建课程' }).click()
    await teacher.getByLabel('课程名称').fill('班级事务实验')
    await teacher.getByLabel('课程简介').fill('仅供本班练习')
    await teacher.getByRole('button', { name: '添加章节' }).click()
    await teacher.getByLabel('章节标题').fill('隔离级别')
    await teacher.getByLabel('章节正文').fill('本次实验比较两种隔离级别。')
    await teacher.getByLabel('讲义文件').setInputFiles({
      name: 'lecture.md', mimeType: 'text/markdown', buffer: Buffer.from('# 回滚实验\n失败后应回滚本次写入。'),
    })
    await teacher.getByText('已导入 1 个章节，请核对后保存', { exact: true }).waitFor()
    assert.equal(await teacher.getByLabel('章节标题').inputValue(), '回滚实验')
    await teacher.getByRole('button', { name: '保存草稿', exact: true }).click()
    await teacher.getByText('草稿已保存', { exact: true }).waitFor()
    await teacher.getByRole('checkbox', { name: /浏览器验收班级/ }).check()
    await teacher.screenshot({ path: path.join(output, 'course-editor.png'), fullPage: true })
    await teacher.getByRole('button', { name: '发布课程', exact: true }).click()
    await teacher.getByRole('dialog').getByRole('button', { name: '确认发布' }).click()
    await teacher.getByText('课程已发布到指定班级', { exact: true }).waitFor()
    await student.goto(site + '/courses')
    const card = student.locator('.course-card').filter({ hasText: '班级事务实验' })
    await card.getByRole('link', { name: '查看课程内容', exact: true }).click()
    const outline = student.getByRole('navigation', { name: '章节目录' })
    await outline.getByRole('link', { name: '回滚实验', exact: true }).click()
    await student.getByText('失败后应回滚本次写入。', { exact: true }).waitFor()
    const progressSelect = student.getByLabel('回滚实验进度', { exact: true })
    await progressSelect.selectOption('completed')
    await student.getByText('章节进度已保存').waitFor()
    await student.getByRole('link', { name: '进入课程问答' }).click()
    await student.locator('.chat-scope-toggle strong').filter({ hasText: '班级事务实验' }).waitFor()
    const qaInput = student.getByRole('textbox', { name: '输入课程问题' })
    await qaInput.fill('这门课程如何处理写入失败后的回滚？')
    await qaInput.press('Enter')
    await student.getByText(/课程原文引用 ·/).click()
    const citation = student.getByRole('link', { name: '查看原文 · 回滚实验', exact: true })
    await citation.click()
    assert.equal(new URL(student.url()).searchParams.has('quote'), false)
    await student.locator('.chapter-body mark').filter({ hasText: '失败后应回滚本次写入。' }).waitFor()
    const citationUrl = student.url()
    console.log('PASS course editing, handout import, publication, student reading and QA scope')

    await teacher.getByRole('button', { name: '返回课程列表' }).click()
    await teacher.getByRole('link', { name: '查看学情', exact: true }).click()
    await teacher.getByLabel('学习进度课程').waitFor()
    assert.match(await teacher.locator('select[aria-label="学习进度课程"] option:checked').innerText(), /班级事务实验/)
    const progress = teacher.locator('table').first().locator('tbody tr td:first-of-type')
    assert.deepEqual((await progress.allTextContents()).sort(), ['0', '1'])
    await teacher.goto(site + '/teacher/courses')
    await teacher.getByRole('button', { name: '编辑与发布' }).click()
    await teacher.getByRole('button', { name: '下架课程' }).click()
    await teacher.getByRole('dialog').getByRole('button', { name: '确认下架' }).click()
    await teacher.getByText('课程已下架', { exact: true }).waitFor()
    await student.goto(site + '/courses')
    await student.getByText('查看课程内容', { exact: true }).first().waitFor()
    assert.equal(await card.count(), 0)
    await student.goto(citationUrl)
    await student.getByRole('alert').filter({ hasText: '未开放或已下架' }).waitFor()
    assert.equal(await student.getByText('失败后应回滚本次写入。', { exact: true }).count(), 0)
    console.log('PASS class-specific progress and withdrawal with public content preserved')
  } catch (error) {
    if (teacher) await teacher.screenshot({ path: path.join(output, 'teacher-failure.png'), fullPage: true }).catch(() => {})
    if (student) await student.screenshot({ path: path.join(output, 'student-failure.png'), fullPage: true }).catch(() => {})
    throw error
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
