import { devices, expect, test, type Browser, type Page } from '@playwright/test'
import { watchErrors } from './helpers'

// Настоящее второе соединение: телефон открывает адрес этого компьютера в сети, а не localhost.
test.describe.configure({ mode: 'serial' })
test.use({ viewport: { width: 1440, height: 900 } })

async function openPhoneDialog(page: Page) {
  await page.goto('/')
  await page.getByRole('navigation').getByRole('button', { name: 'Телефон' }).click()
  const dialog = page.getByRole('dialog')
  const enable = dialog.getByRole('button', { name: 'Включить доступ' })
  await expect(enable.or(dialog.getByTestId('code'))).toBeVisible()
  if (await enable.isVisible()) await enable.click()
  await expect(dialog.getByTestId('code')).toBeVisible()
  await expect(dialog.getByRole('img', { name: /QR-код/ })).toBeVisible()
  return dialog
}
const iphone = (browser: Browser) => {
  const device = { ...devices['iPhone 15']!, defaultBrowserType: undefined }
  return browser.newContext({ ...device, locale: 'ru-RU' })
}

test('телефон: вход по ссылке из QR, поиск, путь, отключение на компьютере', async ({ page, browser }, info) => {
  const dialog = await openPhoneDialog(page)
  await page.screenshot({ path: `e2e/shots/${info.project.name}-pairing.png` })
  const { url } = (await (await page.request.post('/api/v1/phone/invitations', { data: {} })).json()) as { url: string }
  expect(new URL(url).hostname).not.toBe('127.0.0.1')

  const context = await iphone(browser)
  const phone = await context.newPage()
  const errors = watchErrors(phone)
  const claimed = phone.waitForResponse(/\/phone\/claim$/)
  await phone.goto(url)
  const { name } = (await (await claimed).json()) as { name: string }
  await expect(phone.getByRole('button', { name: /Технический склад/ })).toBeVisible()
  expect(phone.url()).not.toContain('pair') // код не остаётся в истории
  await expect(dialog.getByText(`Подключён: ${name}.`)).toBeVisible()

  await phone.getByRole('button', { name: /Технический склад/ }).click()
  const answered = phone.waitForResponse(/\/ask\?/) // до ответа список ещё сменится
  await phone.getByLabel('Поиск предмета').fill('красная краска')
  await answered
  await phone.getByRole('button', { name: /P-014/ }).click()
  await expect(phone.getByTestId('distance')).toHaveText('8 м')
  await expect(phone.getByRole('button', { name: 'Предмет лежит не там' })).toBeVisible()
  await phone.reload() // токен хранится на телефоне
  await expect(phone.getByTestId('distance')).toHaveText('8 м')
  const wide = await phone.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  expect(wide).toBeLessThanOrEqual(0)
  await phone.getByRole('navigation').getByRole('button', { name: 'Ещё' }).click()
  await expect(phone.getByRole('button', { name: 'Значок на экран «Домой»' })).toBeVisible()
  await expect(phone.getByRole('dialog').getByRole('button', { name: 'Телефон' })).toHaveCount(0)
  await phone.keyboard.press('Escape')
  await phone.screenshot({ path: `e2e/shots/${info.project.name}-iphone.png` })
  expect(errors).toEqual([])

  const mine = dialog.getByRole('listitem').filter({ has: page.getByText(name, { exact: true }) })
  await mine.getByRole('button', { name: 'Отключить' }).click()
  await expect(mine).toHaveCount(0)
  await phone.reload()
  await expect(phone.getByLabel('Код с экрана компьютера')).toBeVisible()
  await context.close()
})

test('телефон: код, введённый руками, и неверный код', async ({ page, browser }) => {
  const dialog = await openPhoneDialog(page)
  const code = await dialog.getByTestId('code').textContent()
  const address = await dialog.locator('.pairing .mono').first().textContent()
  const context = await iphone(browser)
  const phone = await context.newPage()
  await phone.goto(`http://${address}`)
  const field = phone.getByLabel('Код с экрана компьютера')
  await field.fill('AAAA-AAAA')
  await phone.getByRole('button', { name: 'Подключить' }).click()
  await expect(phone.getByRole('alert')).toContainText('Код не подходит')
  await field.fill(code!.toLowerCase())
  await phone.getByRole('button', { name: 'Подключить' }).click()
  await expect(phone.getByRole('button', { name: /Технический склад/ })).toBeVisible()
  await context.close()
})

test('лист меток: места стеллажа и предметы', async ({ page }) => {
  const errors = watchErrors(page)
  await page.goto('/')
  await page.getByRole('button', { name: /Технический склад/ }).click()
  await page.getByRole('navigation').getByRole('button', { name: 'Предметы' }).click()
  await page.getByText('Таблица и метки').click()
  await page.getByRole('button', { name: 'Напечатать метки' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('button', { name: 'Напечатать 12 меток', exact: true })).toBeEnabled()
  await expect(dialog.getByText('R1/S1/L1/C1')).toBeVisible()
  await page.emulateMedia({ media: 'print' })
  const printed = page.locator('.print-only figure')
  await expect(printed.first()).toBeVisible()
  await expect(dialog).toBeHidden()
  await expect(printed).toHaveCount(12)
  await page.emulateMedia({ media: 'screen' })
  await dialog.getByRole('button', { name: 'Предметы' }).click()
  await expect(dialog.getByText('P-014')).toBeVisible()
  expect(errors).toEqual([])
})
