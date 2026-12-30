const assert = require('node:assert/strict')
const { run, apiLogin, login, pass, consoleIssues } = require('./assistant_roles_browser.cjs')

process.env.EDU_STATUS_FIXTURE = '1'
const site = 'http://127.0.0.1:5173'
const api = 'http://127.0.0.1:8019/api/v1'
let legacy, published

async function expectDrawnCharts(page, ...kinds) {
  await page.waitForFunction(expected => expected.every(kind => {
    const canvas = document.querySelector(`.chart-${kind} canvas`)
    if (!canvas?.width || !canvas.height) return false
    const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
    let bluePixels = 0
    for (let i = 0; i < pixels.length; i += 4) {
      if (pixels[i + 3] > 100 && pixels[i + 2] > pixels[i] + 65 && pixels[i + 2] > pixels[i + 1] + 40) {
        if (++bluePixels > 25) return true
      }
    }
    return false
  }), kinds)
}

async function call(role, path, expected = 200, body) {
  const token = await apiLogin(role)
  const response = await fetch(api + path, {
    method: body ? 'POST' : 'GET',
    headers: { authorization: 'Bearer ' + token, 'content-type': 'application/json' },
    body: body && JSON.stringify(body),
  })
  assert.equal(response.status, expected, `${path}: ${await response.clone().text()}`)
  return response.json()
}

async function apiChecks() {
  const { items } = await call('student', '/exam/my-submissions')
  legacy = items.find(row => row.exam_title === '未发布专用记录')
  published = items.find(row => row.exam_title === '隔离测试 Java 小测')
  const queue = await call('teacher', '/exam/pending-reviews')
  const row = queue.items.find(item => item.submission_id === legacy.submission_id)
  assert.equal(row.requires_resubmission, true)
  const path = `/exam/submissions/${legacy.submission_id}/return-for-resubmission`
  const version = { submitted_at: row.submitted_at }
  await call('student', path, 403, version)
  await call('outside-teacher', path, 404, version)
  const own = await call('student', '/exam/shareable-exams/' + published.exam_id)
  const peer = await call('peer', '/exam/shareable-exams/' + published.exam_id)
  assert.deepEqual(own.my_submission, { submission_id: published.submission_id, status: 'published' })
  assert.notEqual(peer.my_submission.submission_id, published.submission_id)
  const sessions = await call('student', '/interview/sessions')
  assert.equal(sessions.items.find(item => item.target_position === '旧版面试验收').can_resume, false)
  pass('legacy return authorization, own submission visibility and server resume status')
}

async function browserChecks(browser) {
  const student = await login(browser, 'student', { width: 1280, height: 850 })
  const teacher = await login(browser, 'teacher', { width: 390, height: 840 })
  try {
    const { page } = student
    await page.goto(`${site}/exam/${legacy.submission_id}`)
    await page.getByText('AI 批改完成，等待教师复核', { exact: true }).waitFor()
    await teacher.page.goto(`${site}/teacher/exam-review?submission_id=${legacy.submission_id}`)
    const blockedRow = teacher.page.locator('.mobile-review-item').filter({ hasText: '未发布专用记录' })
    await blockedRow.getByRole('button', { name: '退回重交' }).click()
    await teacher.page.getByRole('button', { name: '确认退回' }).click()
    await teacher.page.getByText('答卷已退回，学生可重新提交。', { exact: true }).waitFor()
    await blockedRow.waitFor({ state: 'hidden' })
    await page.getByText('教师已退回答卷，请核对试卷题号和作答内容后重新上传。', { exact: true }).waitFor({ timeout: 20000 })
    await page.getByRole('link', { name: '重新提交答卷' }).click()
    await page.waitForURL(`**/exam?exam_id=${legacy.exam_id}`)
    await page.locator('input[type=file]').setInputFiles('tests/fixtures/exam/student_answer.docx')
    await page.getByRole('button', { name: '提交答卷', exact: true }).click()
    await page.waitForURL(`**/exam/${legacy.submission_id}`)
    await page.getByText('AI 正在批改中，可以稍后返回查看', { exact: true }).waitFor()
    pass('teacher returns missing legacy review, student notices status and resubmits the same attempt record')

    await page.goto(`${site}/exam?exam_id=${published.exam_id}`)
    const submit = page.getByRole('region', { name: '提交答卷' })
    await submit.getByRole('link', { name: '查看成绩', exact: true }).waitFor()
    assert.equal(await submit.locator('input[type=file]').count(), 0)
    await submit.getByRole('link', { name: '查看成绩', exact: true }).click()
    await page.getByRole('heading', { name: '最终得分' }).waitFor()
    await page.goto(`${site}/exam`)
    const input = page.getByRole('textbox', { name: '试卷编号或分享链接' })
    await input.fill(published.exam_id)
    await input.press('Tab')
    await submit.getByRole('link', { name: '查看成绩', exact: true }).waitFor()
    assert.equal(await submit.locator('input[type=file]').count(), 0)
    pass('both exam link and manual id show grades in place of an unavailable upload')

    await page.goto(`${site}/interview`)
    const legacyInterview = page.locator('.interview-history-table').getByRole('row').filter({ hasText: '旧版面试验收' })
    await legacyInterview.getByText('需重新开始', { exact: true }).waitFor()
    await legacyInterview.getByRole('button', { name: '重新开始' }).click()
    await page.waitForURL(url => url.pathname === '/interview' && url.searchParams.get('position') === '旧版面试验收')
    pass('old interview opens the restart form directly in a clean browser')

    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 850 })
      await page.goto(`${site}/resume`)
      const history = page.locator(width > 900 ? '.resume-history-table' : '.resume-history-mobile')
      await history.getByRole('button', { name: '查看进度', exact: true }).waitFor()
      await history.getByRole('button', { name: '查看失败原因', exact: true }).waitFor()
      await history.getByRole('button', { name: '查看报告', exact: true }).click()
      await page.getByRole('heading', { name: '六维评分', exact: true }).waitFor()
      await expectDrawnCharts(page, 'ring', 'radar')
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width)
    }
    await page.goto(`${site}/resume`)
    await page.getByRole('button', { name: '查看失败原因', exact: true }).click()
    await page.getByText('隔离验收：PDF 无法读取', { exact: true }).waitFor()
    pass('resume progress, failure and report actions match their states at desktop and mobile widths')
    await page.goto(`${site}/interview`)
    await page.getByRole('button', { name: '查看报告', exact: true }).click()
    await expectDrawnCharts(page, 'ring', 'bar')
    pass('scored resume and interview charts paint their series on canvas')
  } finally {
    await Promise.all([student.ctx.close(), teacher.ctx.close()])
  }
  assert.deepEqual(consoleIssues, [])
}

run({ testApi: apiChecks, testBrowser: browserChecks }).catch(error => {
  console.error(error.message)
  process.exitCode = 1
})
