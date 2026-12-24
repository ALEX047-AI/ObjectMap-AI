import { spawn, type ChildProcess } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { expect, test, type Page } from '@playwright/test'
import { clickPassage, watchErrors } from './helpers'

/** Показ для комиссии из docs/DEMO.md: только интерфейс, своя база и настоящий перезапуск сервера. */
const PORT = 8130
const base = `http://127.0.0.1:${PORT}`
const root = mkdtempSync(join(tmpdir(), 'objectmap-demo-'))
let server: ChildProcess

async function start() {
  server = spawn(process.env.OBJECTMAP_PYTHON ?? 'python', ['-c', `from objectmap.cli import main; main(["serve", "--port", "${PORT}"])`], {
    env: { ...process.env, OBJECTMAP_DATABASE_URL: `sqlite:///${join(root, 'demo.db')}`, OBJECTMAP_MEDIA_DIR: join(root, 'media') },
    stdio: 'ignore',
  })
  await expect.poll(() => fetch(`${base}/api/v1/ready`).then((r) => r.status, () => 0), { timeout: 20_000 }).toBe(200)
}
async function stop() {
  const ended = new Promise((done) => server.once('exit', done))
  server.kill()
  await ended
}
test.beforeAll(start)
test.afterAll(stop)

test('показ: поиск, обход, метка, подтверждение, второе помещение, перезапуск', async ({ page, request }) => {
  test.setTimeout(90_000)
  const errors = watchErrors(page)
  const shot = (name: string) => page.screenshot({ path: `e2e/shots/demo-${name}.png` })
  const find = async (p: Page) => {
    await p.getByRole('button', { name: 'Найти', exact: true }).click()
    await p.getByLabel('Поиск предмета').fill('P-014')
    await p.getByRole('button', { name: /P-014/ }).click()
  }
  const distance = page.getByTestId('distance')
  const route = page.getByRole('group', { name: 'Где лежит' })

  // 1. Карта и предмет: адрес, карточка, время подтверждения.
  await page.goto(base)
  await page.getByRole('button', { name: /Технический склад/ }).click()
  await find(page)
  await expect(route).toContainText('Стеллаж R2')
  await expect(route).toContainText('R2/S1/L3/C4')

  // 2. Основной путь и обход на плане и в перспективе, ячейка на схеме стеллажа.
  await expect(distance).toHaveText('8 м')
  await page.getByText('Подробнее').click()
  await expect(page.getByText('Обходной путь')).toBeVisible()
  await expect(page.getByRole('button', { name: /Здесь ваш предмет/ })).toBeVisible()
  await shot('1-план')
  await page.getByRole('button', { name: 'Объём' }).click()
  await expect(page.locator('.scene canvas')).toBeVisible()
  await shot('2-перспектива')
  await page.getByRole('group', { name: 'Вид карты' }).getByRole('button', { name: 'План' }).click()

  // 3. Закрытые проходы: обход, затем честное «пути нет».
  const sid = new URL(page.url()).hash.match(/[0-9a-f-]{36}/)![0]
  const local = { get: (path: string) => request.get(`${base}${path}`) } as typeof request
  for (const [a, b, text] of [['N2', 'A2', '10 м'], ['N3', 'A2', '12 м'], ['N5', 'A2', '']] as const) {
    await clickPassage(page, local, sid, a, b)
    await page.getByLabel('Причина закрытия').fill('Показ: проход занят')
    await page.getByRole('button', { name: 'Закрыть проход' }).click()
    if (text) await expect(distance).toHaveText(text)
  }
  await expect(page.getByRole('alert')).toBeVisible()
  await shot('3-пути-нет')
  for (const [a, b] of [['N2', 'A2'], ['N3', 'A2'], ['N5', 'A2']] as const) {
    await clickPassage(page, local, sid, a, b)
    await page.getByRole('button', { name: 'Открыть проход' }).click()
    await expect(page.getByRole('button', { name: 'Закрыть проход' })).toBeVisible()
  }
  await expect(distance).toHaveText('8 м')

  // 4. Своя метка: скачать из карточки, прочитать как фотографию, указать новое место.
  await page.getByRole('button', { name: 'Предметы', exact: true }).click()
  await page.getByRole('button', { name: /Краска красная/ }).click()
  await page.getByRole('button', { name: 'Метка QR' }).click()
  const saved = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Скачать PNG' }).click()
  const label = await (await saved).path()
  await page.getByRole('button', { name: 'Закрыть', exact: true }).click()
  await page.getByRole('button', { name: /^История/ }).click()
  await page.getByRole('button', { name: 'Сообщить о предмете' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Выбрать фото').setInputFiles(label)
  await expect(dialog.getByRole('region', { name: 'Прочитанные метки' })).toContainText('Краска красная')
  await dialog.getByLabel('Ячейка').selectOption({ label: 'R1/S1/L1/C1' })
  await shot('4-метка')
  await dialog.getByRole('button', { name: 'Отправить на проверку' }).click()
  await expect(dialog).toHaveCount(0)

  // До подтверждения адрес и маршрут прежние.
  await find(page)
  await expect(route).toContainText('R2/S1/L3/C4')
  await expect(page.getByText(/ждёт проверки|нерассмотренное/i).first()).toBeVisible()

  // 5. Подтверждение человеком, новый маршрут и запись в истории.
  await page.getByRole('button', { name: /^История/ }).click()
  await page.getByRole('button', { name: 'Проверить' }).click()
  await dialog.getByRole('button', { name: 'Подтвердить', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await find(page)
  await expect(route).toContainText('R1/S1/L1/C1')
  await shot('5-новое-место')
  await page.getByRole('button', { name: /^История/ }).click()
  await page.getByRole('button', { name: 'Что менялось' }).click()
  const moved = page.getByRole('row', { name: /R2\/S1\/L3\/C4.*R1\/S1\/L1\/C1/ })
  await expect(moved).toBeVisible()
  await expect(page.getByRole('row', { name: /Проход закрыт.*Дальний проход — Подход к R2/ })).toBeVisible()
  await shot('6-журнал')

  // 6. Второе помещение на той же программе.
  await page.locator('.topbar select').selectOption({ label: 'Учебная мастерская' })
  await page.getByRole('button', { name: 'Найти', exact: true }).click()
  await page.getByLabel('Поиск предмета').fill('Штангенциркуль')
  await page.getByRole('button', { name: /M-003/ }).click()
  await expect(route).toContainText('A/S1/L2/C1')
  await shot('7-мастерская')

  // 7. Перезапуск программы: данные на месте.
  await page.goto('about:blank') // при выключенном сервере открытая страница справедливо сообщила бы об обрыве связи
  await stop()
  await start()
  await page.goto(base)
  await page.getByRole('button', { name: /Технический склад/ }).click()
  await find(page)
  await expect(route).toContainText('R1/S1/L1/C1')
  await page.getByRole('button', { name: /^История/ }).click()
  await page.getByRole('button', { name: 'Что менялось' }).click()
  await expect(moved).toBeVisible()
  expect(errors).toEqual([])
})
