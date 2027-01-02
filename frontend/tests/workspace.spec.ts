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
  await generate.evaluate(button => {
    button.click()
    button.click()
  })
  await expect(generate).toBeDisabled()
  await expect(page.getByRole('status')).toHaveText('In progress')
  await expect(page.getByRole('heading', { name: 'Onboarding Guide' })).toBeVisible()
  await expect(page.getByText('Version 1 · Passed review')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Workflow', exact: true })).toContainText('Export')
  await expect(page.getByRole('region', { name: 'Workflow', exact: true })).toContainText('Write the onboarding guide')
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
  await expect(page.getByText('Automatic revision 2', { exact: true })).toBeVisible()
  await expect(page.getByText('Version 3 · Needs attention')).toBeVisible()
  await expect(page.getByText('Address the next steps.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Download Word document' })).toHaveCount(0)
  const request = page.waitForRequest(req => req.method() === 'POST' && req.url().endsWith('/revisions'))
  await page.getByRole('textbox', { name: 'Revision instructions' }).fill('Add a checklist.')
  await page.getByRole('button', { name: 'Request revision' }).click()
  expect((await request).postDataJSON()).toEqual({ expected_version: 3, instructions: 'Add a checklist.' })
  await expect(page.getByText('Version 4 · Passed review')).toBeVisible()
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

test('uses a readable dark scheme and fits mobile, tablet and desktop', async ({ page }) => {
  const prompt = page.getByRole('textbox', { name: 'Document prompt' })
  for (const width of [360, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    await expect(prompt).toHaveCSS('color-scheme', 'dark')
    await expect(prompt).toHaveCSS('font-size', '16px')
    await expect(prompt).toHaveCSS('font-family', /Inter/)
    await expect(prompt).toBeVisible()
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
