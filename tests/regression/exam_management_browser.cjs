// Use the isolated PostgreSQL and locally installed Chromium from the assistant fixture.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { run, apiLogin, send, turn, login, pass, consoleIssues } = require('./assistant_roles_browser.cjs')

const endpoint = 'http://127.0.0.1:8019/api/v1/exam'
const quiz = {
  title: '隔离验收 · 手动试卷',
  description: '阅读题目后提交 Word 答卷。',
  questions: [
    { question_type: 'single_choice', content: '最小质数是多少？\nA. 2\nB. 4', correct_answer: 'A', score: 5 },
    { question_type: 'short_answer', content: '解释数列的递推规则。', correct_answer: '隐私核对专用参考答案', score: 10 },
  ],
}

function simplePdf() {
  const stream = 'BT /F1 20 Tf 40 150 Td (Student question document) Tj ET'
  const entries = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 250] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
  ]
  let body = '%PDF-1.4\n'
  const offsets = ['0000000000 65535 f ']
  for (const [index, item] of entries.entries()) {
    offsets.push(String(body.length).padStart(10, '0') + ' 00000 n ')
    body += `${index + 1} 0 obj\n${item}\nendobj\n`
  }
  return Buffer.from(body + `xref\n0 ${offsets.length}\n${offsets.join('\n')}\ntrailer\n<< /Size ${offsets.length} /Root 1 0 R >>\nstartxref\n${body.length}\n%%EOF\n`)
}

async function call(token, method, url, body, status = 200) {
  const headers = { authorization: 'Bearer ' + token }
  if (body && !(body instanceof FormData)) {
    headers['content-type'] = 'application/json'
    body = JSON.stringify(body)
  }
  const response = await fetch(endpoint + url, { method, headers, body })
  assert.equal(response.status, status, `${method} ${url}: ${response.status === status ? '' : await response.text()}`)
  return response
}

function upload(revision, content) {
  const form = new FormData()
  form.set('revision', String(revision))
  form.set('file', new Blob([content], { type: 'application/pdf' }), 'student-paper.pdf')
  return form
}

let apiPaperId
async function apiChecks() {
  const teacher = await apiLogin('teacher')
  const student = await apiLogin('student')
  const foreignTeacher = await apiLogin('outside-teacher')
  const colleague = await apiLogin('colleague')
  const foreignStudent = await apiLogin('outside')
  await call(student, 'POST', '/management', {}, 403)
  const empty = await (await call(teacher, 'POST', '/management', {}, 201)).json()
  await call(teacher, 'POST', `/management/${empty.id}/publish`, { revision: 0 }, 422)
  const draft = await (await call(teacher, 'POST', '/management', quiz, 201)).json()
  const id = draft.id
  apiPaperId = id
  await call(foreignTeacher, 'GET', `/management/${id}`, null, 404)
  await call(colleague, 'GET', `/management/${id}`, null, 404)
  await call(student, 'GET', `/papers/${id}`, null, 404)
  await call(student, 'GET', `/shareable-exams/${id}`, null, 404)
  assert.doesNotMatch(await (await call(student, 'GET', '/catalog')).text(), new RegExp(id))
  await call(teacher, 'PUT', `/management/${id}/pdf`, upload(0, 'not a PDF'), 422)
  const uploaded = await (await call(teacher, 'PUT', `/management/${id}/pdf`, upload(0, simplePdf()))).json()
  assert.equal(uploaded.revision, 1)
  await call(student, 'GET', `/papers/${id}/pdf`, null, 404)
  await call(foreignTeacher, 'GET', `/papers/${id}/pdf`, null, 404)
  assert.equal((await call(teacher, 'GET', `/papers/${id}/pdf`)).headers.get('content-type'), 'application/pdf')
  await call(teacher, 'PUT', `/management/${id}`, { ...quiz, revision: 0 }, 409)
  pass('teacher authorization, draft privacy, valid PDF and revision checks')

  const publication = { revision: uploaded.revision, catalog_visible: true }
  const publish = () => fetch(endpoint + `/management/${id}/publish`, {
    method: 'POST', headers: { authorization: 'Bearer ' + teacher, 'content-type': 'application/json' },
    body: JSON.stringify(publication),
  })
  assert.deepEqual((await Promise.all([publish(), publish()])).map(res => res.status).sort(), [200, 409])
  const catalog = await (await call(student, 'GET', '/catalog')).json()
  assert.equal(catalog.items.filter(item => item.id === id).length, 1)
  const paper = await (await call(student, 'GET', `/papers/${id}`)).json()
  assert.equal(paper.questions.length, 2)
  assert.doesNotMatch(JSON.stringify(paper), /correct_answer|隐私核对专用参考答案|authoring_draft/)
  assert.deepEqual(Buffer.from(await (await call(student, 'GET', `/papers/${id}/pdf`)).arrayBuffer()), simplePdf())
  await call(foreignStudent, 'GET', `/papers/${id}`, null, 404)
  await call(foreignStudent, 'GET', `/papers/${id}/pdf`, null, 404)
  await call(teacher, 'PUT', `/management/${id}`, { ...quiz, revision: 2 }, 409)
  pass('atomic publication, student catalogue, no answer disclosure or tenant leak')

  const hidden = await (await call(teacher, 'POST', '/management', { ...quiz, title: '仅链接试卷' }, 201)).json()
  await call(teacher, 'POST', `/management/${hidden.id}/publish`, { revision: 0, catalog_visible: false })
  assert.doesNotMatch(await (await call(student, 'GET', '/catalog')).text(), new RegExp(hidden.id))
  await call(student, 'GET', `/shareable-exams/${hidden.id}`)
  await call(student, 'GET', `/papers/${hidden.id}`)
  const shareable = await (await call(teacher, 'GET', '/shareable-exams')).json()
  assert.ok(shareable.items.some(item => item.id === hidden.id))
  assert.ok(shareable.items.some(item => item.title === '隔离测试 Java 小测'))
  const form = new FormData()
  form.set('exam_id', id)
  form.set('file', new Blob([fs.readFileSync('tests/fixtures/exam/student_answer.docx')]), 'answer.docx')
  const submitted = await (await call(student, 'POST', '/submit', form, 202)).json()
  assert.equal(submitted.status, 'ai_processing')
  pass('legacy sharing, link-only publication and existing DOCX submission')

  const original = await turn(teacher, '生成试卷草稿：Python 列表，2 道单选题，每题 5 分', { model_id: 'local-qwen' })
  const meta = original.parts.find(item => item.type === 'meta')
  assert.equal(meta.actual_model_id, 'local-qwen')
  assert.match(meta.paper_turn_id, /^\d+$/)
  const url = `/management/from-chat/${meta.paper_turn_id}`
  await call(student, 'POST', url, null, 403)
  await call(foreignTeacher, 'POST', url, null, 404)
  await call(colleague, 'POST', url, null, 404)
  const saved = await (await call(teacher, 'POST', url)).json()
  assert.equal(saved.is_active, false)
  assert.ok(saved.authoring_draft.questions.length || saved.authoring_draft.reference_text)
  assert.equal((await (await call(teacher, 'POST', url)).json()).id, saved.id)
  await call(student, 'GET', `/papers/${saved.id}`, null, 404)
  pass('actual Qwen draft, authorized import, idempotency and no auto-publication')
}

async function browserChecks(browser, artifacts) {
  const teacher = await login(browser, 'teacher', { width: 1366, height: 900 })
  let publishedId
  let aiPaperId
  try {
    const { page } = teacher
    await page.getByRole('combobox', { name: '回答模型' }).selectOption('local-qwen')
    const reply = await send(page, '生成试卷草稿：数据库主键，2 道选择题，每题 5 分')
    await reply.getByRole('button', { name: '保存为试卷草稿' }).click()
    await page.waitForURL('**/teacher/exams?paper=*')
    await page.getByRole('heading', { name: '编辑试卷草稿' }).waitFor()
    await page.screenshot({ path: path.join(artifacts, 'ai-draft.png') })
    aiPaperId = new URL(page.url()).searchParams.get('paper')
    await page.getByLabel('试卷名称').fill('教师已修订的 AI 试卷')
    await page.getByLabel('学生作答说明').fill('阅读题目后上传 Word 答卷。')
    const removeButtons = page.getByRole('button', { name: '移除此题', exact: true })
    while (await removeButtons.count()) await removeButtons.last().click()
    await page.getByRole('button', { name: '添加题目' }).click()
    await page.getByLabel('题干', { exact: true }).fill('解释数据库主键为何必须唯一。')
    await page.getByLabel('参考答案与评分要点').fill('核对答案仅教师可见')
    await page.getByRole('button', { name: '保存草稿' }).click()
    await page.getByText('草稿已保存。', { exact: true }).waitFor()
    await page.getByRole('radio', { name: '仅通过分享链接访问' }).check()
    await page.getByRole('button', { name: '确认发布', exact: true }).click()
    await page.getByRole('dialog', { name: '确认发布试卷' }).getByRole('button', { name: '发布试卷', exact: true }).click()
    await page.getByText('试卷已发布，仅通过链接访问。').waitFor()
    await page.getByRole('button', { name: '新建试卷' }).click()
    await page.getByLabel('试卷名称').fill('学生列表浏览器验收卷')
    await page.getByRole('button', { name: '添加题目' }).click()
    await page.getByLabel('题干', { exact: true }).fill('请举出一个数据库主键示例。')
    await page.getByLabel('参考答案与评分要点').fill('浏览器验收参考答案')
    await page.getByLabel('试卷卷面 PDF', { exact: false }).setInputFiles({
      name: 'browser-paper.pdf', mimeType: 'application/pdf', buffer: simplePdf(),
    })
    await page.getByText('首次保存草稿后即可识别 PDF 题目。').waitFor()
    await page.getByRole('button', { name: '保存草稿' }).click()
    await page.getByText('草稿已保存。', { exact: true }).waitFor()
    await page.getByRole('button', { name: '确认发布', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '确认发布试卷' })
    await dialog.getByRole('button', { name: '发布试卷', exact: true }).click()
    await page.getByText('试卷已发布到学生试卷列表。', { exact: true }).waitFor()
    publishedId = new URL(page.url()).searchParams.get('paper')
    await page.screenshot({ path: path.join(artifacts, 'teacher-published.png') })
    pass('browser imports, edits and publishes AI draft, then authors another paper and uploads PDF')
  } finally { await teacher.ctx.close() }

  const student = await login(browser, 'peer', { width: 390, height: 840 })
  try {
    const { page } = student
    await page.goto('http://127.0.0.1:5173/dashboard')
    const homePapers = page.getByRole('region', { name: '老师发布的试卷' })
    await homePapers.getByRole('link', { name: '学生列表浏览器验收卷' }).waitFor()
    await page.screenshot({ path: path.join(artifacts, 'student-home.png') })
    await homePapers.getByRole('link', { name: '查看全部' }).click()
    await page.getByRole('region', { name: '老师发布的试卷' })
      .getByRole('link', { name: '学生列表浏览器验收卷' }).click()
    await page.waitForURL(`**/exam?exam_id=${publishedId}`)
    await page.getByText('请举出一个数据库主键示例。', { exact: true }).waitFor()
    assert.equal(await page.getByText('浏览器验收参考答案', { exact: true }).count(), 0)
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: '下载 PDF 卷面' }).click()
    assert.equal((await download).suggestedFilename(), 'browser-paper.pdf')
    await page.getByRole('heading', { name: '提交答卷' }).waitFor()
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390)
    await page.screenshot({ path: path.join(artifacts, 'student-paper.png') })
    await page.goto(`http://127.0.0.1:5173/exam?exam_id=${apiPaperId}`)
    await page.getByText('最小质数是多少？', { exact: false }).waitFor()
    await page.goto(`http://127.0.0.1:5173/exam?exam_id=${aiPaperId}`)
    await page.getByText('解释数据库主键为何必须唯一。', { exact: true }).waitFor()
    assert.equal(await page.getByText('核对答案仅教师可见', { exact: true }).count(), 0)
    pass('browser student discovers and reads the paper, downloads PDF and retains the share route')
  } finally { await student.ctx.close() }
  assert.deepEqual(consoleIssues, [])
  pass('browser no unhandled errors or external requests')
}

run({ testApi: apiChecks, testBrowser: browserChecks }).catch(error => {
  console.error(error.message)
  process.exitCode = 1
})
