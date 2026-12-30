// Run from the repository root after building the frontend. All API responses are simulated in Chromium.
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const path = require('node:path')

const { chromium } = require(process.env.EDU_PLAYWRIGHT_PACKAGE || 'playwright')
const dist = path.resolve(process.env.EDU_TEST_DIST || 'frontend/dist')
const screenshots = process.env.EDU_UIUX_ARTIFACTS
const baseline = process.env.EDU_UIUX_BASELINE
const publicSite = process.env.EDU_EXPECT_PUBLIC_SITE
const classroom = { id: 'one', name: '测试班', member_count: 0, course_id: 'fixture-python', course_ids: ['fixture-python'] }
const site = 'http://127.0.0.1:4173'
const api = '/api/v1'
const examId = '30000000-0000-4000-8000-000000000071'
const draftId = '30000000-0000-4000-8000-000000000072'
const pdfDraftId = '30000000-0000-4000-8000-000000000073'
const studentExamId = '30000000-0000-4000-8000-000000000074'
const pdfDraftTitle = '测试卷面上传重试'
const courses = [
  { course_id: 'fixture-python', title: 'Python 浏览器测试课程', description: '函数与装饰器', document_count: 5 },
  { course_id: 'fixture-database', title: '数据库浏览器测试课程', description: '事务与查询', document_count: 2 },
]
const longAnswer = '事务的隔离级别决定了并发读取的可见性。'.repeat(45) + '完整回答结尾'
const chapter = { course_id: 'fixture-python', course_title: courses[0].title, chapter_id: 'intro', title: '装饰器入门', status: 'not_started' }
const plan = { id: 'fixture-plan', title: '测试学习计划', status: 'active', tasks: [] }
const review = { review_id: 'fixture-review', status: 'done', weighted_score: 85, created_at: '2026-12-30T10:15:00Z' }
const version = { id: 'fixture-version', name: '测试简历', version_no: 1, status: 'done', latest_review_id: review.review_id, latest_review: review }
const published = { id: examId, title: '已发布测试卷', is_active: true, catalog_visible: true, revision: 1, paper_filename: null }
const mime = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png', '.woff2': 'font/woff2' }

async function openRole(browser, role) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 850 }, serviceWorkers: 'block', reducedMotion: 'reduce' })
  await context.addInitScript((userRole) => {
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async text => { window.copied = text } } })
    localStorage.setItem('edu-agent-token', 'browser-regression-fixture')
    localStorage.setItem('edu-agent-user', JSON.stringify({ userId: userRole, role: userRole, tenantId: 'fixture', username: userRole }))
  }, role)

  const requests = []
  const unexpected = []
  const errors = []
  let failCatalog = false
  let failNextCreate = false
  let failNextPdf = false
  let handouts = 0
  let resumeUploads = 0
  let saved = null
  const get = new Map([
    ['/student/profile', { nickname: '回归测试学生', target_position: null }],
    ['/auth/me', { username: role, role }],
    ['/learning/summary', { progress: [chapter, { ...chapter, chapter_id: 'next', title: '讲义章节 #6' }],
      plans: [plan], tasks: [{ id: 'task-11', title: '11', status: 'pending' }], retests: [] }],
    ['/learning/plans/' + plan.id, plan],
    ['/qa/courses', { items: courses }],
    ['/chat/history', { messages: [{ role: 'assistant', content: longAnswer,
      meta: { assistant_workflow: { workflow_id: 'plan', links: [], draft_ids: ['step-one'],
        steps: [{ id: 'step-one', action_type: 'study_plan', step: 1 }] }, sources: ['模拟数据库讲义'], answer_mode: 'rag', actual_model_id: 'local-qwen' } }] }],
    ['/assistant/drafts', { items: [{ id: 'step-one', action_type: 'study_plan', status: 'draft', revision: 0,
      payload: { title: '助手计划', tasks: [{ title: '完成模拟练习' }] } }] }],
    ['/chat/models', { default_model_id: 'auto', models: [{ id: 'auto', name: '自动选择', available: true, capabilities: [] }] }],
    ['/teaching/courses', { items: [
      { id: 'first', title: '已发布课程示例', updated_at: '2026-12-30', chapter_count: 5, is_published: true, class_ids: ['one'] },
      { id: 'second', title: '草稿课程示例', updated_at: '2026-12-30', chapter_count: 0, is_published: false, class_ids: [] },
    ] }],
    ['/resume/reviews', { items: [review], total: 1 }],
    ['/resume/versions', { items: [version], total: 1 }],
    ['/interview/sessions', { items: [], total: 0 }],
    ['/exam/catalog', { items: [] }],
    ['/exam/my-submissions', { items: [] }],
    ['/exam/shareable-exams', { items: [published] }],
    ['/exam/pending-reviews', { items: [], total: 0 }],
    ['/exam/shareable-exams/' + studentExamId, { id: studentExamId, title: '模拟可提交试卷' }],
    ['/exam/papers/' + studentExamId, { id: studentExamId, title: '模拟可提交试卷', questions: [] }],
    ['/exam/management/' + examId, published],
    ['/teaching/classes', { items: [classroom], courses: ['fixture-python'], course_titles: { 'fixture-python': courses[0].title } }],
    ['/teaching/classes/one', { ...classroom, members: [], progress_courses: [], exams: [] }],
  ])

  function respond(method, endpoint, request) {
    if (method === 'GET' && endpoint === '/qa/courses' && failCatalog) {
      failCatalog = false
      return [503, { detail: '模拟课程接口故障' }]
    }
    if (method === 'GET' && endpoint === '/exam/management') return [200, { items: saved ? [saved, published] : [published] }]
    if (method === 'GET' && saved && endpoint === '/exam/management/' + saved.id) return [200, saved]
    if (method === 'POST' && endpoint === '/exam/management') {
      if (failNextCreate) {
        failNextCreate = false
        return [503, { detail: '模拟草稿保存失败，可重试' }]
      }
      const draft = request.postDataJSON()
      const id = draft.title === pdfDraftTitle ? pdfDraftId : draftId
      saved = { id, title: draft.title, is_active: false, catalog_visible: true, revision: 0, paper_filename: null, authoring_draft: draft }
      return [201, saved]
    }
    if (method === 'PUT' && saved && endpoint === `/exam/management/${saved.id}/pdf`) {
      if (failNextPdf) {
        failNextPdf = false
        return [503, { detail: '模拟卷面上传失败，可重试' }]
      }
      saved = { ...saved, revision: 1, paper_filename: 'fixture.pdf' }
      return [200, saved]
    }
    if (method === 'POST' && saved && endpoint === `/exam/management/${saved.id}/recognize`) {
      return [200, {
        warnings: [], contains_answers: false,
        questions: [{ question_type: 'short_answer', content: 'PDF 识别出的模拟题干', correct_answer: '', knowledge_tag: '', score: 5 }],
      }]
    }
    if (method === 'GET' && endpoint === '/exam/shareable-exams/' + examId) return [403, { detail: '模拟访问权限不足' }]
    if (method === 'POST' && endpoint === '/teaching/courses/import') {
      return ++handouts === 1 ? [422, { detail: '模拟讲义解析失败' }]
        : [200, { chapters: [{ id: 'chapter-one', title: '导入章节', content: '讲义正文' }] }]
    }
    if (method === 'POST' && endpoint === '/resume/upload') {
      return ++resumeUploads === 1
        ? [422, { detail: '模拟 PDF 解析失败' }]
        : [503, { detail: '模拟简历服务暂时不可用' }]
    }
    if (method === 'POST' && endpoint === '/exam/submit') return [400, { detail: '模拟 Word 答卷无法读取' }]
    if (method === 'PUT' && endpoint === `/learning/courses/${chapter.course_id}/chapters/${chapter.chapter_id}/progress`) {
      return [200, { ...chapter, ...request.postDataJSON() }]
    }
    if (method === 'GET' && get.has(endpoint)) return [200, get.get(endpoint)]
    unexpected.push(`${method} ${endpoint}`)
    return [501, { detail: '浏览器回归尚未模拟此请求' }]
  }

  await context.route('**/*', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.pathname.startsWith(api + '/')) {
      const method = request.method()
      const endpoint = url.pathname.slice(api.length)
      const headers = {
        'access-control-allow-origin': site,
        'access-control-allow-methods': 'GET, POST, PUT, PATCH, DELETE, OPTIONS',
        'access-control-allow-headers': 'authorization, content-type',
      }
      if (method === 'OPTIONS') return route.fulfill({ status: 204, headers })
      requests.push({ method, endpoint, body: request.postData() })
      const [status, json] = respond(method, endpoint, request)
      return route.fulfill({ status, headers, json })
    }
    if (url.origin !== site) {
      unexpected.push(request.method() + ' ' + url.origin + url.pathname)
      return route.abort()
    }
    const file = path.resolve(dist, '.' + decodeURIComponent(url.pathname))
    const filename = request.isNavigationRequest() ? path.join(dist, 'index.html') : file
    if (!filename.startsWith(dist + path.sep)) return route.fulfill({ status: 404 })
    try {
      return await route.fulfill({ body: await fs.readFile(filename), contentType: mime[path.extname(filename)] })
    } catch (error) {
      if (error.code !== 'ENOENT') throw error
      return route.fulfill({ status: 404 })
    }
  })
  const page = await context.newPage()
  await page.clock.setFixedTime(new Date('2026-12-30T04:00:00Z'))
  page.setDefaultTimeout(10000)
  page.on('pageerror', error => errors.push(error.message))
  return {
    context, page, requests, unexpected, errors,
    catalogFailsOnce: () => { failCatalog = true },
    draftFailsOnce: () => { failNextCreate = true },
    pdfFailsOnce: () => { failNextPdf = true },
  }
}

function countRequests(session, method, endpoint) {
  return session.requests.filter(request => request.method === method && request.endpoint === endpoint).length
}

async function capture(page, name) {
  if (!screenshots && !baseline) return
  const image = await page.screenshot({ animations: 'disabled', caret: 'hide' })
  if (screenshots) await fs.writeFile(path.join(screenshots, name), image, { flag: 'wx' })
  if (!baseline) return
  const reference = await fs.readFile(path.join(baseline, name))
  if (reference.equals(image)) return
  const changed = await page.evaluate(async buffers => {
    const pixels = await Promise.all(buffers.map(async data => {
      const bitmap = await createImageBitmap(new Blob([Uint8Array.from(atob(data), c => c.charCodeAt(0))]))
      const canvas = new OffscreenCanvas(bitmap.width, bitmap.height)
      const ctx = canvas.getContext('2d')
      ctx.drawImage(bitmap, 0, 0)
      return ctx.getImageData(0, 0, bitmap.width, bitmap.height)
    }))
    const [a, b] = pixels
    if (a.width !== b.width || a.height !== b.height) return 1
    let differences = 0
    for (let i = 0; i < a.data.length; i += 4) {
      if ([0, 1, 2].some(offset => Math.abs(a.data[i + offset] - b.data[i + offset]) > 16)) differences++
    }
    return differences / (a.width * a.height)
  }, [reference.toString('base64'), image.toString('base64')])
  assert.ok(changed <= 0.002, name + ' changed by ' + (100 * changed).toFixed(3) + '%')
}

async function checkViewports(session, views) {
  const { page } = session
  for (const width of [375, 768, 1280]) {
    await page.setViewportSize({ width, height: 850 })
    for (const { route, ready } of views) {
      await page.goto(site + route)
      await page.getByText(ready, { exact: true }).first().waitFor({ state: 'visible' })
      if (route === '/chat') {
        await page.getByRole('button', { name: '保存修改' }).waitFor()
        await page.waitForFunction(() => {
          const chat = document.querySelector('.transcript')
          return chat && chat.scrollHeight - chat.scrollTop - chat.clientHeight < 2
        })
        await page.getByRole('button', { name: '回到最新消息 ↓' }).waitFor({ state: 'hidden' })
      }
      if (route.endsWith('?share=1')) await page.getByRole('combobox', { name: '选择试卷' }).selectOption(examId)
      await page.evaluate(async () => {
        await document.fonts.ready
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
      })
      const scrollWidth = await page.evaluate(() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth))
      assert.ok(scrollWidth <= width, `${route} at ${width}px extends to ${scrollWidth}px`)
      const extra = await page.locator('#workspace-content').evaluate(el => el.scrollWidth - el.clientWidth)
      assert.ok(extra <= 1, route + ' workspace overflows by ' + extra + 'px at ' + width)
      if (screenshots || baseline) {
        const name = route.replace(/^\//, '').replace(/[^a-z0-9-]/gi, '-')
        await capture(page, name + '-' + width + '.png')
      }
    }
  }
}

async function checkStudent(session) {
  const { page } = session
  session.catalogFailsOnce()
  await page.goto(site + '/courses')
  await page.getByText('课程暂时无法加载。', { exact: false }).waitFor()
  await page.getByRole('button', { name: '重试', exact: true }).click()
  await page.getByRole('heading', { name: courses[0].title }).waitFor()
  const search = page.getByRole('searchbox', { name: '搜索课程' })
  await search.fill('  pYTHON  ')
  await page.getByRole('heading', { name: courses[1].title }).waitFor({ state: 'hidden' })
  await search.fill('无此关键词')
  await page.getByText(/没有匹配的课程/).waitFor()
  await page.getByRole('button', { name: '清除搜索', exact: false }).click()
  await page.getByRole('heading', { name: courses[1].title }).waitFor()
  await page.getByRole('combobox', { name: '章节或讲义数量' }).selectOption('medium')
  await page.getByText('1 / 2 门课程').waitFor()
  await page.getByRole('combobox', { name: '课程归属' }).selectOption('public')
  await page.getByText('0 / 2 门课程').waitFor()
  await page.getByRole('button', { name: '重置筛选' }).click()
  await page.getByText('2 / 2 门课程').waitFor()
  console.log('PASS 课程请求失败后重试、搜索、归属及数量组合、无结果与清除')
  await page.goto(site + '/chat')
  const expand = page.getByRole('button', { name: '展开完整回答' })
  await expand.waitFor()
  assert.equal(await expand.getAttribute('aria-expanded'), 'false')
  await page.getByText('会话范围 · 通用问答', { exact: true }).waitFor()
  await page.locator('.model-label').filter({ hasText: '本地 Qwen' }).waitFor()
  await page.getByText('参考来源 · 1').click()
  await page.getByText('模拟数据库讲义').waitFor()
  await expand.click()
  await page.getByText(/完整回答结尾/).waitFor()
  await page.getByRole('button', { name: '收起回答' }).click()
  await page.getByRole('button', { name: '复制回答', exact: true }).click()
  await page.getByText('已复制', { exact: true }).waitFor()
  assert.equal(await page.evaluate(() => window.copied), longAnswer)
  await page.getByRole('textbox', { name: '第 1 项任务标题' }).fill('    ')
  await page.getByText('请填写第 1 项任务标题').waitFor()
  assert.equal(await page.getByRole('button', { name: '保存修改' }).isDisabled(), true)
  assert.equal(await page.getByRole('button', { name: '确认并执行' }).isDisabled(), true)
  console.log('PASS 历史回答显示范围、来源与模型，复制全文和助手空值校验')

  await page.goto(site + '/learning')
  await page.getByText('第 6 节讲义（标题暂不可用）', { exact: true }).waitFor()
  await page.getByText('学习任务 11', { exact: true }).waitFor()
  assert.equal(await page.locator('.course-progress').count(), 1)
  const progress = page.getByRole('combobox', { name: /章节进度.*装饰器入门/ })
  await progress.click()
  await progress.press('Escape')
  await progress.press('ArrowDown')
  await page.getByText('章节进度已保存', { exact: true }).waitFor()
  assert.equal(await progress.inputValue(), 'in_progress')
  await page.getByRole('button', { name: '新建计划', exact: true }).click()
  const planDialog = page.getByRole('dialog', { name: '新建学习计划' })
  const planButton = planDialog.getByRole('button', { name: '创建计划' })
  assert.equal(await planButton.isDisabled(), true)
  await planDialog.getByText('请至少填写一项学习任务', { exact: true }).waitFor()
  await planDialog.getByPlaceholder('例如：复习 Python 装饰器').fill('回归任务')
  assert.equal(await planButton.isEnabled(), true)
  await planDialog.getByRole('textbox', { name: '计划标题' }).fill('  ')
  assert.equal(await planButton.isDisabled(), true)
  await planDialog.getByRole('button', { name: '取消', exact: true }).click()

  await page.getByRole('button', { name: '编辑任务', exact: true }).click()
  await page.getByRole('button', { name: '添加计划任务', exact: true }).click()
  const taskDialog = page.getByRole('dialog', { name: '添加计划任务' })
  const saveTask = taskDialog.getByRole('button', { name: '保存任务' })
  assert.equal(await saveTask.isDisabled(), true)
  await taskDialog.getByText('请填写任务名称', { exact: true }).waitFor()
  await taskDialog.getByRole('textbox', { name: '任务名称' }).fill('回归任务')
  assert.equal(await saveTask.isEnabled(), true)
  await taskDialog.getByRole('button', { name: '取消', exact: true }).click()
  assert.equal(countRequests(session, 'POST', '/learning/plans'), 0)
  assert.equal(countRequests(session, 'POST', '/learning/tasks'), 0)
  console.log('PASS 学习进度控件点击与保存，学习计划和任务校验')

  await page.goto(site + '/resume')
  const picker = page.locator('input[type=file]')
  await picker.setInputFiles({ name: 'wrong.txt', mimeType: 'text/plain', buffer: Buffer.from('not a PDF') })
  await page.getByRole('alert').filter({ hasText: '请选择 .pdf 文件' }).waitFor()
  const reviewButton = page.getByRole('button', { name: '开始审查', exact: true })
  assert.equal(await reviewButton.isDisabled(), true, '格式不符时禁用审查按钮')
  await picker.setInputFiles({ name: 'empty.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(0) })
  await page.getByRole('alert').filter({ hasText: '文件为空' }).waitFor()
  assert.equal(await reviewButton.isDisabled(), true)
  await picker.setInputFiles({ name: 'oversize.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(10 * 1024 * 1024 + 1) })
  await page.getByRole('alert').filter({ hasText: '文件超过 10 MiB' }).waitFor()
  assert.equal(await reviewButton.isDisabled(), true)
  await picker.setInputFiles({ name: 'forged.pdf', mimeType: 'application/pdf', buffer: Buffer.from('not a PDF') })
  await reviewButton.click()
  await page.getByRole('alert').filter({ hasText: '无法读取有效的 PDF 简历' }).waitFor()
  assert.equal(countRequests(session, 'POST', '/resume/upload'), 0)
  await picker.setInputFiles({ name: 'fixture.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') })
  assert.equal(await reviewButton.isEnabled(), true, '更换为有效文件后恢复审查按钮')
  await reviewButton.click()
  await page.getByRole('alert').filter({ hasText: '模拟 PDF 解析失败' }).first().waitFor()
  const retry = page.getByRole('button', { name: '重试上传', exact: true })
  await retry.click()
  await page.getByRole('alert').filter({ hasText: '模拟简历服务暂时不可用' }).first().waitFor()
  assert.equal(countRequests(session, 'POST', '/resume/upload'), 2)
  await page.getByRole('button', { name: '移除', exact: true }).click()
  assert.equal(await reviewButton.isDisabled(), true, '移除文件后禁用审查按钮')
  await page.getByRole('button', { name: '新建修改稿', exact: true }).click()
  const edit = page.getByRole('dialog', { name: /简历修改稿/ })
  const saveVersion = edit.getByRole('button', { name: '确认保存新版本' })
  assert.equal(await saveVersion.isDisabled(), true)
  await edit.getByText('请填写简历内容', { exact: true }).waitFor()
  await edit.getByRole('textbox', { name: '简历内容' }).fill('测试简历正文')
  assert.equal(await saveVersion.isEnabled(), true)
  await edit.getByRole('button', { name: '取消', exact: true }).click()
  assert.equal(countRequests(session, 'POST', '/resume/versions'), 0)
  console.log('PASS 简历格式、空文件、大小和签名校验，模拟解析失败与重试，空修改稿校验')

  await page.goto(site + '/interview')
  const resume = page.getByRole('combobox', { name: '关联简历（可选）' })
  const resumeVersion = page.getByRole('combobox', { name: '简历版本（可选）' })
  await resume.locator(`option[value="${review.review_id}"]`).waitFor({ state: 'attached' })
  await resume.click()
  await resume.press('Escape')
  await resume.press('ArrowDown')
  assert.equal(await resumeVersion.inputValue(), version.id)
  await resume.selectOption('')
  await resumeVersion.selectOption(version.id)
  assert.equal(await resume.inputValue(), review.review_id)
  console.log('PASS 模拟面试简历与版本下拉框互相联动')

  await page.goto(site + '/teacher/exams')
  await page.waitForURL(site + '/dashboard')
  assert.equal(countRequests(session, 'GET', '/exam/management'), 0)
  await page.goto(site + `/exam?exam_id=${examId}`)
  await page.getByText('权限不足', { exact: true }).first().waitFor()
  console.log('PASS 学生侧教师路由限权及答卷接口拒绝反馈')

  await page.goto(site + `/exam?exam_id=${studentExamId}`)
  await page.getByText('模拟可提交试卷', { exact: true }).first().waitFor()
  const answerPicker = page.locator('input[type=file]')
  const submit = page.getByRole('button', { name: '提交答卷', exact: true })
  await answerPicker.setInputFiles({ name: 'wrong.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4') })
  await page.getByRole('alert').filter({ hasText: '请选择 .docx 文件' }).waitFor()
  assert.equal(await submit.isDisabled(), true)
  await answerPicker.setInputFiles({ name: 'bad.docx', mimeType: 'application/octet-stream', buffer: Buffer.from('wrong signature') })
  await submit.click()
  await page.getByRole('alert').filter({ hasText: '无法读取 Word 答卷' }).waitFor()
  assert.equal(countRequests(session, 'POST', '/exam/submit'), 0)
  await answerPicker.setInputFiles({ name: 'fixture.docx', mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', buffer: Buffer.from([80, 75, 3, 4]) })
  await submit.click()
  await page.getByRole('alert').filter({ hasText: '提交未通过' }).waitFor()
  assert.equal(countRequests(session, 'POST', '/exam/submit'), 1)
  console.log('PASS 答卷格式保护和模拟服务端解析失败反馈')
}

async function checkTeacher(session) {
  const { page } = session
  await page.goto(site + '/teacher/classes')
  const invite = page.getByRole('button', { name: '复制邀请链接' })
  await invite.waitFor()
  if (publicSite) {
    await invite.click()
    await page.waitForFunction(expected => window.copied === expected, publicSite + '/join-class/one')
  } else assert.equal(await invite.isDisabled(), true)
  await page.getByRole('button', { name: '新建班级' }).click()
  const createClass = page.getByRole('button', { name: '创建班级', exact: true })
  assert.equal(await createClass.isDisabled(), true)
  await page.getByLabel('班级名称').fill('模拟新班级')
  assert.equal(await createClass.isDisabled(), true)
  const chip = page.getByRole('group', { name: '课程（可多选）' }).getByRole('button', { name: courses[0].title })
  await chip.press('Space')
  assert.equal(await chip.getAttribute('aria-pressed'), 'true')
  assert.equal(await createClass.isEnabled(), true)
  console.log('PASS 班级邀请链接状态、班级必填提示和键盘课程多选')
  await page.goto(site + '/teacher/courses')
  await page.getByRole('heading', { name: '已发布课程示例' }).waitFor()
  await page.getByRole('combobox', { name: '发布状态' }).selectOption('live')
  await page.getByRole('combobox', { name: '课程归属' }).selectOption('one')
  await page.getByRole('combobox', { name: '章节数量' }).selectOption('medium')
  await page.getByText('1 / 2 门课程').waitFor()
  await page.getByRole('combobox', { name: '发布状态' }).selectOption('draft')
  await page.getByText('0 / 2 门课程').waitFor()
  await page.getByRole('button', { name: '新建课程' }).click()
  assert.equal(await page.getByRole('button', { name: '保存草稿' }).isDisabled(), true)
  const handout = page.getByLabel('讲义文件')
  await handout.setInputFiles({ name: 'invalid.pdf', mimeType: 'application/pdf', buffer: Buffer.from('not PDF') })
  await page.getByText(/无法读取有效的 PDF 讲义/).waitFor()
  assert.equal(countRequests(session, 'POST', '/teaching/courses/import'), 0)
  await handout.setInputFiles({ name: 'fixture.md', mimeType: 'text/markdown', buffer: Buffer.from('# Synthetic course notes') })
  await page.getByRole('alert').filter({ hasText: '模拟讲义解析失败' }).first().waitFor()
  await page.getByRole('button', { name: '重试导入' }).click()
  await page.getByLabel('章节标题').waitFor()
  assert.equal(await page.getByLabel('章节正文').inputValue(), '讲义正文')
  assert.equal(countRequests(session, 'POST', '/teaching/courses/import'), 2)
  let releaseRequest
  const delayed = new Promise(resolve => { releaseRequest = resolve })
  await page.route('**/teaching/courses/import', async route => {
    await delayed
    await route.abort().catch(() => {})
  }, { times: 1 })
  await handout.setInputFiles({ name: 'cancel.md', mimeType: 'text/markdown', buffer: Buffer.from('# 取消') })
  await page.getByRole('progressbar', { name: '讲义上传进度' }).waitFor()
  await page.getByRole('button', { name: /^取消(上传|等待)$/ }).click()
  releaseRequest()
  await page.getByText('已取消导入，现有章节未改变。').waitFor()
  assert.equal(await page.getByLabel('章节正文').inputValue(), '讲义正文')
  console.log('PASS 教师状态、班级和章节筛选，讲义校验、解析异常、重试和取消')
  await page.goto(site + '/teacher/exams')
  await page.getByRole('button', { name: published.title, exact: false }).waitFor()
  const copyPaper = page.getByRole('button', { name: '复制提交链接' })
  await copyPaper.waitFor()
  if (publicSite) {
    await copyPaper.click()
    await page.waitForFunction(expected => window.copied === expected, publicSite + '/exam?exam_id=' + examId)
  } else assert.equal(await copyPaper.isDisabled(), true)
  await page.getByRole('button', { name: '新建试卷', exact: true }).click()
  const title = page.getByRole('textbox', { name: '试卷名称' })
  await title.waitFor()
  await page.waitForURL(url => !url.searchParams.has('paper'))
  const save = page.getByRole('button', { name: '保存草稿', exact: true })
  assert.equal(await save.isDisabled(), true)
  assert.equal(countRequests(session, 'POST', '/exam/management'), 0)
  await title.fill('测试手动试卷')
  await page.getByRole('button', { name: '添加题目', exact: true }).click()
  await page.getByRole('button', { name: '定位第 1 题' }).click()
  assert.equal(await page.getByRole('textbox', { name: '题干', exact: true }).evaluate(el => document.activeElement === el), true)
  await page.getByRole('combobox', { name: '题型' }).selectOption('single_choice')
  await page.getByRole('textbox', { name: '题干', exact: true }).fill('请选择正确的选项')
  await page.getByRole('textbox', { name: '选项 A', exact: true }).fill('第一项')
  await page.getByRole('textbox', { name: '选项 B', exact: true }).fill('第二项')
  await page.getByRole('radio', { name: '选项 B 为正确答案' }).check()
  for (const type of ['multi_choice', 'judge', 'short_answer', 'code']) {
    await page.getByRole('button', { name: '添加题目', exact: true }).click()
    const row = page.locator('fieldset.question').last()
    await row.getByRole('combobox', { name: '题型' }).selectOption(type)
    assert.equal(await save.isDisabled(), true)
    await row.getByRole('textbox', { name: '题干', exact: true }).fill('模拟题目 ' + type)
    if (type === 'multi_choice') {
      await row.getByRole('textbox', { name: '选项 A', exact: true }).fill('第一项')
      assert.equal(await save.isDisabled(), true)
      await row.getByRole('textbox', { name: '选项 B', exact: true }).fill('第二项')
      await row.getByRole('checkbox', { name: '选项 A 为正确答案' }).check()
      await row.getByText('请选择至少两个正确答案').waitFor()
      assert.equal(await save.isDisabled(), true)
      await row.getByRole('checkbox', { name: '选项 B 为正确答案' }).check()
    } else if (type === 'judge') {
      await row.getByRole('combobox', { name: '正确答案' }).selectOption('正确')
    } else {
      await row.getByLabel(type === 'code' ? '参考实现与判分要点' : '参考答案与评分要点').fill('参考 ' + type)
    }
  }
  await save.click()
  await page.getByText('草稿已保存。', { exact: true }).waitFor()
  await page.waitForURL(url => url.searchParams.get('paper') === draftId)
  assert.equal(countRequests(session, 'POST', '/exam/management'), 1)
  const firstSave = session.requests.find(request => request.method === 'POST' && request.endpoint === '/exam/management')
  const firstDraft = JSON.parse(firstSave.body)
  assert.equal(firstDraft.title, '测试手动试卷')
  assert.deepEqual(firstDraft.questions.map(q => q.correct_answer), ['B', 'AB', '正确', '参考 short_answer', '参考 code'])
  assert.equal(await page.getByRole('button', { name: '确认发布', exact: true }).isEnabled(), true)
  assert.match(firstDraft.questions[0].content, /A\. 第一项\nB\. 第二项/)
  for (const width of [375, 768, 1280]) {
    await page.setViewportSize({ width, height: 850 })
    const editor = page.getByRole('region', { name: '试卷编辑', exact: true })
    await page.locator('fieldset.question').first().scrollIntoViewIfNeeded()
    await page.locator('fieldset.question').first().evaluate(el => el.scrollIntoView({ block: 'center', behavior: 'instant' }))
    const overflow = await editor.evaluate(el => el.scrollWidth - el.clientWidth)
    assert.ok(overflow <= 1, '题目编辑区在 ' + width + 'px 下溢出 ' + overflow + 'px')
    await capture(page, 'teacher-questions-' + width + '.png')
  }
  console.log('PASS 新建试卷仅编辑，首次保存仅 POST 一次并保留五类题目与答案')

  await page.getByRole('button', { name: '新建试卷', exact: true }).click()
  await title.fill('模拟保存失败的试卷')
  session.draftFailsOnce()
  await save.click()
  await page.getByRole('alert').filter({ hasText: '模拟草稿保存失败，可重试' }).first().waitFor()
  assert.equal(await title.inputValue(), '模拟保存失败的试卷')
  await save.click()
  await page.getByText('草稿已保存。', { exact: true }).waitFor()
  assert.equal(countRequests(session, 'POST', '/exam/management'), 3)
  console.log('PASS 草稿接口失败后保留输入并可重试')

  await page.getByRole('button', { name: '新建试卷', exact: true }).click()
  await title.fill(pdfDraftTitle)
  await page.getByLabel('试卷卷面 PDF', { exact: false }).setInputFiles({
    name: 'invalid.pdf', mimeType: 'application/pdf', buffer: Buffer.from('missing PDF signature'),
  })
  await page.getByText(/无法读取有效的 PDF 卷面/).waitFor()
  assert.equal(countRequests(session, 'POST', '/exam/management'), 3)
  await page.getByLabel('试卷卷面 PDF', { exact: false }).setInputFiles({
    name: 'fixture.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.4'),
  })
  await page.getByText('首次保存草稿后即可识别 PDF 题目。', { exact: true }).waitFor()
  session.pdfFailsOnce()
  await save.click()
  await page.getByRole('alert').filter({ hasText: '模拟卷面上传失败，可重试' }).first().waitFor()
  await page.waitForURL(url => url.searchParams.get('paper') === pdfDraftId)
  assert.equal(countRequests(session, 'POST', '/exam/management'), 4)
  await page.getByRole('button', { name: '重试上传 PDF', exact: true }).click()
  await page.getByText(/已填入 1 道题/).waitFor()
  assert.equal(countRequests(session, 'POST', '/exam/management'), 4)
  assert.equal(countRequests(session, 'PUT', `/exam/management/${pdfDraftId}/pdf`), 2)
  assert.equal(countRequests(session, 'POST', `/exam/management/${pdfDraftId}/recognize`), 1)
  console.log('PASS 试卷已创建但卷面上传失败时重用同一草稿，重试后自动识题')

  await page.goto(site + '/teacher/exam-review')
  await page.getByText('暂无待复核答卷', { exact: true }).waitFor()
  await page.getByRole('button', { name: '重新检查', exact: true }).click()
  await page.getByRole('button', { name: '查看分享设置' }).click()
  await page.getByRole('combobox', { name: '选择试卷' }).selectOption(examId)
  const copy = page.getByRole('button', { name: '复制链接', exact: true })
  const instructions = page.getByRole('button', { name: '复制分享说明', exact: true })
  if (publicSite) {
    const expected = publicSite + '/exam?exam_id=' + examId
    assert.equal(await page.getByLabel('学生答卷提交链接').inputValue(), expected)
    await copy.click()
    await page.waitForFunction(url => window.copied === url, expected)
    await instructions.click()
    await page.waitForFunction(url => window.copied?.includes('上传 Word 答卷') && window.copied.endsWith(url), expected)
  } else {
    await page.getByText(/公开分享地址不可用/).waitFor()
    assert.equal(await copy.isDisabled(), true)
    assert.equal(await instructions.isDisabled(), true)
  }
  console.log('PASS 教师复核空状态引导与' + (publicSite ? '公开分享地址复制' : '未配置公开地址时禁止复制'))
}

async function main() {
  const { publicSiteLink } = await import('../../frontend/src/utils/url.ts')
  const href = '/exam?exam_id=' + examId
  for (const siteUrl of ['', 'http://localhost:3000', 'http://127.0.0.1', 'http://[::1]', 'ftp://invalid.example']) {
    assert.equal(publicSiteLink(href, { VITE_PUBLIC_SITE_URL: siteUrl }), '')
  }
  const env = { VITE_PUBLIC_SITE_URL: 'https://school.example/edu/', VITE_API_BASE_URL: '/gateway' }
  assert.equal(publicSiteLink(href, env), 'https://school.example/edu' + href)
  assert.equal(publicSiteLink(href, { ...env, VITE_API_BASE_URL: 'http://127.0.0.1:8000' }), '')
  console.log('PASS 分享地址配置与本机地址拦截')
  await fs.access(path.join(dist, 'index.html'))
  if (baseline && screenshots) assert.notEqual(path.resolve(baseline), path.resolve(screenshots))
  if (screenshots) assert.ok((await fs.stat(screenshots)).isDirectory(), 'EDU_UIUX_ARTIFACTS must name an existing directory')
  const browser = await chromium.launch({ executablePath: process.env.EDU_CHROMIUM_EXECUTABLE, headless: true })
  try {
    const student = await openRole(browser, 'student')
    const teacher = await openRole(browser, 'teacher')
    await checkStudent(student)
    await checkTeacher(teacher)
    await checkViewports(student, [
      { route: '/courses', ready: courses[0].title },
      { route: '/learning', ready: chapter.title },
      { route: '/chat', ready: '展开完整回答' },
      { route: '/resume', ready: '上传简历' },
      { route: '/interview', ready: '开始模拟面试' },
      { route: '/exam', ready: '提交答卷' },
    ])
    await checkViewports(teacher, [
      { route: '/teacher/classes', ready: '复制邀请链接' },
      { route: '/teacher/courses', ready: '已发布课程示例' },
      { route: '/teacher/exams', ready: '编辑试卷草稿' },
      { route: '/teacher/exam-review', ready: '暂无待复核答卷' },
      { route: '/teacher/exam-review?share=1', ready: '选择试卷' },
    ])
    console.log('PASS 师生 12 个页面状态在 375 / 768 / 1280 px 无页面级横向溢出')
    if (baseline) console.log('PASS 36 张截图与基线对比')
    assert.deepEqual([...student.unexpected, ...teacher.unexpected], [])
    assert.deepEqual([...student.errors, ...teacher.errors], [])
    console.log('PASS 未发出真实 API 或外部请求，页面无未捕获错误')
  } finally {
    await browser.close()
  }
}

main().catch(error => {
  console.error(error)
  process.exitCode = 1
})
