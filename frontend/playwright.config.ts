import { defineConfig } from '@playwright/test'

const baseURL = 'http://127.0.0.1:18080'

export default defineConfig({
  testDir: './tests',
  use: { baseURL, channel: process.env.PLAYWRIGHT_CHANNEL, trace: 'retain-on-failure' },
  webServer: {
    command: 'npm run dev -- --mode e2e --port 18080',
    url: baseURL,
  },
})
