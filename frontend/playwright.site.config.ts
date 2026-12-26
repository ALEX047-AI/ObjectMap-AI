import { defineConfig, devices } from '@playwright/test'

// Готовый сайт (python scripts/build_site.py) с простого файлового сервера и из вложенной папки, как на GitHub Pages.
const python = process.env.OBJECTMAP_PYTHON ?? 'python'
const executablePath = process.env.CHROMIUM_PATH
const wide = { width: 1440, height: 900 }

export default defineConfig({
  testDir: 'e2e-site',
  outputDir: 'e2e/results',
  workers: 2,
  timeout: 150_000,
  expect: { timeout: 60_000 }, // первый запуск программы внутри браузера занимает секунды
  use: { baseURL: 'http://127.0.0.1:8130/site/', locale: 'ru-RU', timezoneId: 'Europe/Moscow', actionTimeout: 60_000 },
  projects: [
    { name: 'chromium', use: { viewport: wide, launchOptions: { executablePath } } },
    { name: 'firefox', use: { ...devices['Desktop Firefox'], viewport: wide } },
    { name: 'safari', use: { ...devices['Desktop Safari'], viewport: wide } },
  ],
  webServer: { command: `${python} -m http.server 8130 --bind 127.0.0.1 --directory ../build`, url: 'http://127.0.0.1:8130/site/', reuseExistingServer: false },
})
