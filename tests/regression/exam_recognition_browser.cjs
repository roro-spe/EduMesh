const assert = require('node:assert/strict')
const { spawnSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { run, apiLogin, login, pass, consoleIssues } = require('./assistant_roles_browser.cjs')

const site = 'http://127.0.0.1:5173'
const api = 'http://127.0.0.1:8019/api/v1/exam'
const bundle = process.env.EDU_RECOGNITION_SOURCE
const manifest = JSON.parse(fs.readFileSync(path.join(bundle, '03-教师资料', 'manifest.json'), 'utf8'))
const sample = manifest[0]
const samplePdf = fs.readFileSync(path.join(bundle, sample.paper))
const sampleJson = JSON.parse(fs.readFileSync(path.join(bundle, sample.draft), 'utf8'))

function file(bytes) {
  const data = new FormData()
  data.set('file', new Blob([bytes], { type: 'application/pdf' }), 'fixture.pdf')
  return data
}

async function call(token, method, url, body, status = 200) {
  const headers = { authorization: 'Bearer ' + token }
  if (body && !(body instanceof FormData)) {
    headers['content-type'] = 'application/json'
    body = JSON.stringify(body)
  }
  const response = await fetch(api + url, { method, headers, body })
  assert.equal(response.status, status, response.status !== status ? await response.text() : '')
  return response
}

function pdfWith(heading) {
  const source = [
    'import fitz,sys',
    'd=fitz.open()',
    'p=d.new_page()',
    'if sys.argv[1]:',
    '    p.insert_text((40,80), sys.argv[1], fontname="china-s")',
    'sys.stdout.buffer.write(d.tobytes())',
  ].join('\n')
  const proc = spawnSync(path.resolve('.venv/Scripts/python.exe'), ['-B', '-c', source, heading], { windowsHide: true })
  assert.equal(proc.status, 0, proc.stderr.toString())
  return proc.stdout
}

let storedPaper
async function apiChecks() {
  const teacher = await apiLogin('teacher')
  const student = await apiLogin('student')
  const colleague = await apiLogin('colleague')
  const blank = await (await call(teacher, 'POST', '/management', { title: '待重新识别的旧草稿' }, 201)).json()
  const management = `/management/${blank.id}`
  storedPaper = blank.id
  await call(student, 'POST', management + '/recognize', file(samplePdf), 403)
  await call(colleague, 'POST', management + '/recognize', file(samplePdf), 404)
  const upload = file(samplePdf)
  upload.set('revision', '0')
  await call(teacher, 'PUT', management + '/pdf', upload)
  const stored = await (await call(teacher, 'POST', management + '/recognize', new FormData())).json()
  assert.equal(stored.questions.length, 5)
  const normalized = value => value.normalize('NFKC').replace(/\s+/g, '')
  for (const entry of manifest) {
    const expected = JSON.parse(fs.readFileSync(path.join(bundle, entry.draft), 'utf8'))
    const scanned = await (await call(teacher, 'POST', management + '/recognize', file(fs.readFileSync(path.join(bundle, entry.paper))))).json()
    assert.deepEqual(scanned.questions.map(q => q.score), expected.questions.map(q => q.score))
    assert.deepEqual(scanned.questions.map(q => q.question_type), expected.questions.map(q => q.question_type))
    assert.deepEqual(scanned.questions.map(q => normalized(q.content)), expected.questions.map(q => normalized(q.content)))
    assert.ok(scanned.questions.every(q => q.correct_answer === ''))
  }
  assert.equal((await (await call(teacher, 'GET', management)).json()).authoring_draft.questions.length, 0)
  await call(teacher, 'POST', management + '/recognize', file(pdfWith('')), 422)
  pass('15 real questions match source and scores, existing PDF, scan-only feedback and ownership')

  const guarded = await (await call(teacher, 'POST', '/management', sampleJson, 201)).json()
  const keyPdf = file(pdfWith('参考答案'))
  keyPdf.set('revision', '0')
  await call(teacher, 'PUT', `/management/${guarded.id}/pdf`, keyPdf)
  await call(teacher, 'POST', `/management/${guarded.id}/publish`, { revision: 1 })
  const visible = await (await call(student, 'GET', `/papers/${guarded.id}`)).json()
  assert.equal(visible.paper_filename, null)
  assert.equal(visible.questions.length, 5)
  await call(student, 'GET', `/papers/${guarded.id}/pdf`, null, 404)
  await call(teacher, 'GET', `/papers/${guarded.id}/pdf`)
  pass('detected answer sheet kept out of student downloads')

  const answers = await (await call(teacher, 'POST', management + '/draft-answers', {
    questions: [{ question_type: 'single_choice', content: '2 + 2 等于多少？\nA. 4\nB. 3' }],
  })).json()
  assert.ok(answers.items.some(item => item.number === 1 && /^[A-H]$/.test(item.answer)))
  assert.equal((await (await call(teacher, 'GET', management)).json()).authoring_draft.questions.length, 0)
  pass('actual local model drafts answers without saving or publishing')
}

async function browserChecks(browser, artifacts) {
  const { ctx, page } = await login(browser, 'teacher', { width: 1366, height: 900 })
  try {
    await page.goto(`${site}/teacher/exams?paper=${storedPaper}`)
    await page.getByRole('button', { name: '从 PDF 识别题目' }).click()
    await page.getByText(/已填入 5 道题/).waitFor()
    assert.equal(await page.getByRole('textbox', { name: /^题干/ }).count(), 5)
    await page.getByRole('textbox', { name: /^题干/ }).first().fill('教师手工改过的题干')
    await page.getByRole('button', { name: '从 PDF 识别题目' }).click()
    await page.getByRole('button', { name: '保留现有题目' }).waitFor()
    assert.equal(await page.getByRole('textbox', { name: /^题干/ }).first().inputValue(), '教师手工改过的题干')
    await page.getByRole('button', { name: '保留现有题目' }).click()
    await page.getByRole('button', { name: '新建试卷' }).click()
    await page.getByRole('dialog', { name: '离开试卷编辑' }).getByRole('button', { name: '放弃修改' }).click()
    await page.getByLabel('试卷名称').fill('识题联调演示卷')
    await page.getByLabel('试卷卷面 PDF', { exact: false }).setInputFiles(path.join(bundle, sample.paper))
    await page.getByText('首次保存草稿后即可识别 PDF 题目。').waitFor()
    await page.getByRole('button', { name: '保存草稿' }).click()
    await page.getByText(/已填入 5 道题/).waitFor()
    assert.equal(await page.getByRole('textbox', { name: /^题干/ }).count(), 5)
    assert.equal(await page.getByLabel('分值', { exact: true }).last().inputValue(), '12')
    assert.equal(await page.getByRole('button', { name: '确认发布', exact: true }).isDisabled(), true)
    await page.getByLabel('导入教师参考答案 JSON').setInputFiles(path.join(bundle, sample.draft))
    await page.getByText(/已按题干匹配补齐 5 道题/).waitFor()
    await page.getByRole('button', { name: '保存草稿' }).click()
    await page.getByText('草稿已保存。').waitFor()
    await page.getByLabel('分值', { exact: true }).last().fill('13')
    assert.equal(await page.getByRole('button', { name: '确认发布', exact: true }).isDisabled(), true)
    await page.getByRole('button', { name: '保存草稿' }).click()
    await page.getByText('草稿已保存。').waitFor()
    await page.screenshot({ path: path.join(artifacts, 'recognized-paper.png'), animations: 'disabled' })
    await page.getByRole('button', { name: '确认发布', exact: true }).click()
    await page.getByRole('dialog', { name: '确认发布试卷' }).getByRole('button', { name: '发布试卷', exact: true }).click()
    await page.getByText('试卷已发布到学生试卷列表。').waitFor()
    const id = new URL(page.url()).searchParams.get('paper')
    const student = await apiLogin('student')
    const view = await (await call(student, 'GET', `/papers/${id}`)).json()
    assert.equal(view.questions.length, 5)
    assert.equal(view.questions[4].score, 13)
    assert.doesNotMatch(JSON.stringify(view), /correct_answer/)
    pass('browser reuses old PDF, protects teacher edits, and auto-fills new upload through confirmed publication')
  } finally { await ctx.close() }
  assert.deepEqual(consoleIssues, [])
}

run({ testApi: apiChecks, testBrowser: browserChecks }).catch(error => {
  console.error(error.message)
  process.exitCode = 1
})
