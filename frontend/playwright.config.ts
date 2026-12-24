import { defineConfig, devices } from '@playwright/test'

// Настоящий сервер на отдельной временной базе; интерфейс берётся собранный (npm run build).
const python = process.env.OBJECTMAP_PYTHON ?? 'python'
const executablePath = process.env.CHROMIUM_PATH
const port = 8123

export default defineConfig({
  testDir: 'e2e',
  outputDir: 'e2e/results',
  fullyParallel: true, // у каждого сценария своё пространство
  workers: 4,
  timeout: 40_000,
  expect: { timeout: 8_000 },
  use: { baseURL: `http://127.0.0.1:${port}`, locale: 'ru-RU', timezoneId: 'Europe/Moscow', actionTimeout: 8_000, trace: 'retain-on-failure', launchOptions: { executablePath } },
  projects: [
    { name: 'desktop', use: { viewport: { width: 1440, height: 900 } } },
    { name: 'tablet', use: { viewport: { width: 768, height: 1024 } }, testMatch: ['navigator.spec.ts', 'layout.spec.ts'] },
    { name: 'phone', use: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }, testMatch: ['simple.spec.ts', 'layout.spec.ts'] },
    // Движок Safari. Это не сам iPhone: приложение на симуляторе проверяет ios/ в GitHub Actions
    { name: 'safari', use: { ...devices['iPhone 15'], launchOptions: {} }, testMatch: ['simple.spec.ts', 'layout.spec.ts', 'phone.spec.ts'] },
  ],
  webServer: (['local', 'token'] as const).map((mode, i) => ({
    command: `${python} e2e/server.py ${port + i} ${mode}`,
    url: `http://127.0.0.1:${port + i}/api/v1/health`,
    reuseExistingServer: false,
  })),
})
