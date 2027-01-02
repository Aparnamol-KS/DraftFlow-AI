import { defineConfig } from '@playwright/test'

const channel = process.env.DRAFTFLOW_TEST_BROWSER
const backend = 'http://127.0.0.1:8017'
const frontend = 'http://127.0.0.1:5177'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  use: { baseURL: frontend, channel },
  webServer: [
    {
      command: `${process.env.DRAFTFLOW_TEST_PYTHON ?? 'uv run --offline --no-sync python'} -m uvicorn mock_workspace:app --app-dir tests --host 127.0.0.1 --port 8017 --no-access-log`,
      cwd: '..',
      url: `${backend}/health`,
      env: { GROQ_API_KEY: 'offline-test-key' },
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5177 --strictPort --bypass-lock',
      url: frontend,
      env: { DRAFTFLOW_PROXY_TARGET: backend },
    },
  ],
})
