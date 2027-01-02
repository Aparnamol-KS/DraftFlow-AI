import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.route('https://fonts.googleapis.com/**', route => route.abort())
  await page.goto('/')
})

test('validates by keyboard and submits once, then previews safely and downloads Word', async ({ page }) => {
  const prompt = page.getByRole('textbox', { name: 'Document prompt' })
  const generate = page.getByRole('button', { name: 'Generate document' })
  let posts = 0
  page.on('request', request => {
    if (request.method() === 'POST' && new URL(request.url()).pathname === '/runs') posts += 1
  })
  await page.keyboard.press('Tab')
  await expect(prompt).toBeFocused()
  await expect(prompt).toHaveCSS('outline-style', 'solid')
  await prompt.fill(' abc ')
  await page.keyboard.press('Tab')
  await expect(generate).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('alert')).toContainText('Enter between 5 and 5,000 characters.')
  expect(posts).toBe(0)
  await prompt.fill('Write an onboarding guide with a Markdown security example.')
  await generate.dblclick()
  await expect(generate).toBeDisabled()
  await expect(page.getByRole('status')).toHaveText('In progress')
  const progress = page.getByRole('list', { name: 'Workflow progress' })
  await expect(progress.locator('[aria-current="step"]')).toContainText('Running')
  await expect(page.getByRole('heading', { name: 'Onboarding Guide' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Onboarding Guide', exact: true })).toHaveCount(1)
  await expect(page.getByRole('heading', { name: 'First week', exact: true })).toBeVisible()
  await expect(page.getByText('Version 1 · Passed review')).toBeVisible()
  await expect(page.getByRole('status')).toHaveText('Completed')
  await expect(progress.getByRole('listitem')).toHaveText([
    /Plan\s*Completed/, /Draft\s*Completed/, /Review\s*Completed/, /Export\s*Completed/,
  ])
  const historyToggle = page.getByRole('button', { name: 'Execution history (4)' })
  const history = page.getByRole('list', { name: 'Execution history' })
  await expect(history).toBeHidden()
  await expect(historyToggle).toHaveAttribute('aria-expanded', 'false')
  await historyToggle.focus()
  await page.keyboard.press('Enter')
  await expect(historyToggle).toHaveAttribute('aria-expanded', 'true')
  await expect(history).toContainText('Write the onboarding guide')
  await page.keyboard.press('Enter')
  await expect(history).toBeHidden()
  await expect(page.getByRole('cell', { name: 'Orientation' })).toBeVisible()
  await expect(page.getByLabel('Code block')).toContainText('Onboarding checklist')
  await expect(page.locator('article script, article img, article [onerror], article a[href^="javascript:"]')).toHaveCount(0)
  expect(posts).toBe(1)
  const downloaded = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download Word document' }).click()
  expect((await downloaded).suggestedFilename()).toBe('Onboarding_Guide.docx')
})

test('displays exhausted automatic attempts and sends a versioned revision through the real API', async ({ page }) => {
  await page.getByRole('textbox', { name: 'Document prompt' }).fill('Write a guide that always needs changes.')
  await page.getByRole('button', { name: 'Generate document' }).click()
  await expect(page.getByRole('status')).toHaveText('Needs attention', { timeout: 10000 })
  const workflow = page.getByRole('region', { name: 'Workflow', exact: true })
  const progress = workflow.getByRole('list', { name: 'Workflow progress' })
  await expect(progress.getByRole('listitem')).toHaveCount(4)
  await expect(progress.getByRole('listitem').filter({ hasText: 'Review' })).toContainText('Changes requested')
  await expect(progress.getByRole('listitem').filter({ hasText: 'Export' })).toContainText('Not reached')
  const revisionCount = workflow.getByText('2 automatic revisions', { exact: true })
  await expect(revisionCount).toBeVisible()
  const historyToggle = workflow.getByRole('button', { name: 'Execution history (7)' })
  const [statusBox, countBox, toggleBox] = await Promise.all([
    workflow.getByRole('status').boundingBox(), revisionCount.boundingBox(), historyToggle.boundingBox(),
  ])
  expect(Math.abs(statusBox!.y - countBox!.y)).toBeLessThan(4)
  expect(Math.abs(statusBox!.y - toggleBox!.y)).toBeLessThan(5)
  await historyToggle.click()
  const history = workflow.getByRole('list', { name: 'Execution history' })
  await expect(history.getByText('Automatic revision 2', { exact: true })).toBeVisible()
  await expect(history.getByText('Review', { exact: true })).toHaveCount(3)
  await historyToggle.click()
  await expect(page.getByText('Version 3 · Needs attention')).toBeVisible()
  await expect(page.getByText('Address the next steps.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Download Word document' })).toHaveCount(0)
  const request = page.waitForRequest(req => req.method() === 'POST' && req.url().endsWith('/revisions'))
  await page.getByRole('textbox', { name: 'Revision instructions' }).fill('Add a checklist.')
  await page.getByRole('button', { name: 'Request revision' }).click()
  expect((await request).postDataJSON()).toEqual({ expected_version: 3, instructions: 'Add a checklist.' })
  await expect(page.getByText('Version 4 · Passed review')).toBeVisible()
  await expect(progress.getByRole('listitem').filter({ hasText: 'Plan' })).toContainText('Reused')
  await expect(workflow.getByText('Requested revision', { exact: true }).filter({ visible: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Download Word document' })).toBeEnabled()
  await page.route('**/documents/*', route => route.fulfill({ status: 404, json: { detail: 'Document not found.' } }))
  await page.getByRole('button', { name: 'Download Word document' }).click()
  await expect(page.getByRole('alert')).toContainText('Document not found.')
})

test('reports a revision timeout while keeping the previous reviewed version and instructions', async ({ page }) => {
  await page.getByRole('textbox', { name: 'Document prompt' }).fill('Write an onboarding guide.')
  await page.getByRole('button', { name: 'Generate document' }).click()
  await expect(page.getByText('Version 1 · Passed review')).toBeVisible()
  const revision = page.getByRole('textbox', { name: 'Revision instructions' })
  await revision.fill('Test a failed revision.')
  await page.getByRole('button', { name: 'Request revision' }).click()
  await expect(page.getByRole('status')).toHaveText('Timed out')
  const progress = page.getByRole('list', { name: 'Workflow progress' })
  await expect(progress.getByRole('listitem').filter({ hasText: 'Draft' })).toContainText('Failed')
  await expect(progress.getByRole('listitem').filter({ hasText: 'Review' })).toContainText('Not reached')
  await expect(page.getByRole('alert')).toContainText('Your previous draft is still available.')
  await expect(revision).toHaveValue('Test a failed revision.')
  await expect(page.getByText('Version 1 · Passed review')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Download Word document' })).toBeEnabled()
})

for (const [status, message] of [
  [502, 'Could not connect to the AI provider.'],
  [504, 'Document generation exceeded its time limit.'],
  [503, 'All generation slots are busy.'],
] as const) {
  test(`shows ${status} and retains the prompt`, async ({ page }) => {
    await page.route('**/runs', route => route.fulfill({
      status, json: { detail: { message } }, headers: { 'X-Correlation-ID': 'test-reference' },
    }))
    const prompt = page.getByRole('textbox', { name: 'Document prompt' })
    await prompt.fill('Write a guide for the team.')
    await page.getByRole('button', { name: 'Generate document' }).click()
    await expect(page.getByRole('alert')).toContainText(message)
    await expect(page.getByRole('alert')).toContainText('test-reference')
    await expect(prompt).toHaveValue('Write a guide for the team.')
    await expect(page.getByRole('button', { name: 'Generate document' })).toBeEnabled()
  })
}

test('shows a failed review and leaves export unreached', async ({ page }) => {
  const run = {
    id: 'failed-review',
    correlation_id: 'test-reference',
    operation: 'generation',
    draft: null,
    status: 'failed',
    error: { status_code: 502, code: 'generation_failed', message: 'The AI provider returned an unusable response.' },
    stages: [
      { stage: 'planning', status: 'completed', draft_version: null },
      { stage: 'draft_content', status: 'completed', draft_version: 1 },
      { stage: 'review_content', status: 'failed', draft_version: 1 },
    ].map(step => ({ ...step, description: null, automatic_revision: null, review: null })),
  }
  await page.route('**/runs', route => route.fulfill({ status: 202, json: run }))
  await page.getByRole('textbox', { name: 'Document prompt' }).fill('Write a guide for the team.')
  await page.getByRole('button', { name: 'Generate document' }).click()
  const workflow = page.getByRole('region', { name: 'Workflow', exact: true })
  await expect(workflow.getByRole('status')).toHaveText('Failed')
  const progress = workflow.getByRole('list', { name: 'Workflow progress' })
  await expect(progress.getByRole('listitem').filter({ hasText: 'Review' })).toContainText('Failed')
  await expect(progress.getByRole('listitem').filter({ hasText: 'Export' })).toContainText('Not reached')
  await expect(page.getByRole('alert')).toContainText(run.error.message)
})

test('uses a readable dark scheme and fits mobile, tablet and desktop', async ({ page }) => {
  const prompt = page.getByRole('textbox', { name: 'Document prompt' })
  const workflow = page.getByRole('region', { name: 'Workflow', exact: true })
  const progress = workflow.getByRole('list', { name: 'Workflow progress' })
  const editor = page.getByRole('region', { name: 'Create document' })
  const preview = page.getByRole('region', { name: 'Draft preview' })
  const header = page.getByRole('banner')
  const heading = header.getByRole('heading', { name: 'Document workspace', level: 1 })
  await expect(heading).toBeVisible()
  await expect(page.getByText('Create a draft, review it, and export it to Word.', { exact: true })).toHaveCount(0)
  await expect(progress.getByText('Pending', { exact: true })).toHaveCount(4)
  for (const width of [320, 360, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    await expect(prompt).toHaveCSS('color-scheme', 'dark')
    await expect(prompt).toHaveCSS('font-size', '16px')
    await expect(prompt).toHaveCSS('font-family', /Inter/)
    await expect(prompt).toBeVisible()
    const [headerBox, titleBox, brandBox, workflowBox, editorBox, previewBox, firstStep, lastStep] = await Promise.all([
      header.boundingBox(), heading.boundingBox(), header.getByText('DraftFlow AI', { exact: true }).boundingBox(),
      workflow.boundingBox(), editor.boundingBox(), preview.boundingBox(),
      progress.getByRole('listitem').first().boundingBox(),
      progress.getByRole('listitem').last().boundingBox(),
    ])
    expect(headerBox!.height).toBeLessThan(60)
    expect(titleBox!.x).toBeGreaterThan(brandBox!.x + brandBox!.width)
    expect(workflowBox!.y - (headerBox!.y + headerBox!.height)).toBeLessThanOrEqual(16)
    expect(editorBox!.y - (workflowBox!.y + workflowBox!.height)).toBeLessThanOrEqual(16)
    expect(editorBox!.y).toBeGreaterThan(workflowBox!.y + workflowBox!.height)
    expect(previewBox!.y).toBeGreaterThan(workflowBox!.y + workflowBox!.height)
    expect(workflowBox!.x).toBe(editorBox!.x)
    expect(workflowBox!.x + workflowBox!.width).toBeCloseTo(previewBox!.x + previewBox!.width)
    if (width < 640) {
      expect(lastStep!.y).toBeGreaterThan(firstStep!.y)
      expect(workflowBox!.height).toBeLessThan(145)
    } else {
      expect(lastStep!.y).toBe(firstStep!.y)
      expect(workflowBox!.height).toBeLessThan(105)
    }
    if (width === 1440) {
      expect(previewBox!.y).toBe(editorBox!.y)
      expect(previewBox!.x).toBeGreaterThan(editorBox!.x + editorBox!.width)
      expect(previewBox!.width).toBeGreaterThan(editorBox!.width)
    } else {
      expect(previewBox!.y).toBeGreaterThan(editorBox!.y + editorBox!.height)
    }
  }
  await prompt.fill('Write an onboarding guide.')
  await page.getByRole('button', { name: 'Generate document' }).click()
  await expect(page.getByRole('heading', { name: 'Onboarding Guide' })).toBeVisible()
  await page.setViewportSize({ width: 360, height: 900 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
})

test('resumes polling after a connection interruption', async ({ page }) => {
  await expect(page.getByText('No draft to preview')).toBeVisible()
  await page.route(/\/runs\/[a-f0-9]{32}$/, route => route.abort(), { times: 1 })
  await page.getByRole('textbox', { name: 'Document prompt' }).fill('Write an onboarding guide.')
  await page.getByRole('button', { name: 'Generate document' }).click()
  await expect(page.getByRole('alert')).toContainText('Could not reach DraftFlow AI')
  await expect(page.getByRole('button', { name: 'Generate document' })).toBeDisabled()
  await page.getByRole('button', { name: 'Resume status updates' }).click()
  await expect(page.getByText('Version 1 · Passed review')).toBeVisible()
})
