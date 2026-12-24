import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { freshSpace, search, watchErrors } from './helpers'

const open = async (page: Page, request: APIRequestContext, name: string) => {
  const space = await freshSpace(request, name)
  await page.goto(`/#/${space}/navigator`)
  return space
}

test('вопросы обычными словами: ответ, свободные места, содержимое стеллажа', async ({ page, request }) => {
  const errors = watchErrors(page)
  await open(page, request, 'Вопросы')
  const search = page.getByLabel('Поиск предмета')
  const answer = page.locator('.answer')
  await page.getByRole('button', { name: 'где свободное место' }).click()
  await expect(answer).toContainText('Свободных мест')
  await search.fill('сколько белой краски')
  await expect(answer).toContainText('Краска белая')
  await search.fill('как пройти к красной краске')
  await expect(page.getByRole('button', { name: /P-014/ })).toBeVisible()
  await search.press('Enter')
  await expect(page.getByTestId('distance')).toHaveText('8 м')
  expect(errors).toEqual([])
})

test('сбор по списку: порядок, шаг за шагом, обновление страницы, количество не меняется', async ({ page, request }, info) => {
  const errors = watchErrors(page)
  const space = await open(page, request, 'Сбор')
  await page.getByRole('button', { name: 'Собрать список' }).click()
  for (const [text, code] of [['P-014', /P-014/], ['F-101', /F-101/], ['E-205', /E-205/]] as const) {
    await search(page, text)
    await page.getByRole('button', { name: code }).click()
    await expect(page.getByRole('button', { name: code })).toHaveAttribute('aria-pressed', 'true')
  }
  await page.getByRole('button', { name: 'Построить обход: 3 предмета' }).click()
  const stops = page.getByRole('list', { name: 'Остановки' }).locator('> li')
  await expect(stops).toHaveCount(3)
  const total = await page.getByTestId('tour-distance').textContent()
  await expect(page.locator('.stop')).toHaveCount(3)
  await expect(page.locator('polyline.route')).toHaveCount(1)
  await page.screenshot({ path: `e2e/shots/${info.project.name}-tour.png` })
  await page.reload()
  await expect(page.getByTestId('tour-distance')).toHaveText(total!)
  for (let i = 0; i < 3; i++) {
    await expect(stops.nth(i)).toHaveAttribute('aria-current', 'step')
    await page.getByRole('button', { name: 'Взял' }).click()
  }
  await expect(page.getByText('Всё собрано.')).toBeVisible()
  const found = await (await request.get(`/api/v1/search?space_id=${space}&q=P-014`)).json()
  expect(found.items[0].total_quantity).toBe(6)
  await page.getByRole('button', { name: 'Завершить' }).click()
  await expect(page.getByRole('heading', { name: 'Что найти?' })).toBeVisible()
  expect(errors).toEqual([])
})

test('найти по фото: предмет узнан по виду, чужой снимок не узнан', async ({ page, request }, info) => {
  const errors = watchErrors(page)
  const space = await open(page, request, 'Фото')
  const found = await (await request.get(`/api/v1/search?space_id=${space}&q=P-014`)).json()
  // Пространство для сценария импортировано без картинок: фотография добавляется через интерфейс.
  const demo = await (await request.get('/api/v1/spaces')).json()
  const source = demo.items.find((s: { name: string }) => s.name === 'Технический склад').id
  const original = await (await request.get(`/api/v1/search?space_id=${source}&q=P-014`)).json()
  const picture = await (await request.get(`/api/v1/media/${original.items[0].image_id}`)).body()
  await page.goto(`/#/${space}/catalog?product=${found.items[0].id}`)
  await page.getByText(/Фото для узнавания/).click()
  await page.locator('.more input[type=file]').setInputFiles({ name: 'p.png', mimeType: 'image/png', buffer: picture })
  await expect(page.getByText('Фото для узнавания: 1')).toBeVisible()

  // «Снимок»: та же вещь мельче, повёрнута и на другом фоне.
  const shot = await page.evaluate(async (data) => {
    const image = new Image()
    image.src = `data:image/png;base64,${data}`
    await image.decode()
    const canvas = Object.assign(document.createElement('canvas'), { width: 1200, height: 900 })
    const g = canvas.getContext('2d')!
    g.fillStyle = '#b9a98f'
    g.fillRect(0, 0, 1200, 900)
    g.translate(620, 440)
    g.rotate(0.35)
    g.drawImage(image, -280, -280, 560, 560)
    return canvas.toDataURL('image/jpeg', 0.8).split(',')[1]!
  }, picture.toString('base64'))
  await page.goto(`/#/${space}/navigator`)
  await page.getByRole('button', { name: 'По фото' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Выбрать фото').setInputFiles({ name: 'a.jpg', mimeType: 'image/jpeg', buffer: Buffer.from(shot, 'base64') })
  await expect(dialog.getByRole('button', { name: /Краска красная/ })).toBeVisible()
  await expect(dialog.locator('.scan-preview polygon')).toHaveCount(1)
  await page.screenshot({ path: `e2e/shots/${info.project.name}-look.png` })
  await dialog.getByRole('button', { name: /Краска красная/ }).click()
  await expect(page.getByTestId('distance')).toHaveText('8 м')
  expect(errors).toEqual([])
})

test('новое помещение: план по размерам, публикация, предмет, путь', async ({ page }, info) => {
  const errors = watchErrors(page)
  await page.goto('/')
  await page.getByRole('button', { name: 'Новое помещение' }).first().click()
  await page.getByRole('dialog').getByLabel('Название').fill(`Кладовая ${Date.now()}`)
  await page.getByRole('dialog').getByRole('button', { name: 'Создать' }).click()
  await page.getByRole('navigation').getByRole('button', { name: 'План' }).click()
  await page.getByRole('button', { name: 'Нарисовать по размерам' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Ширина комнаты, м, число').fill('6')
  await dialog.getByLabel('Ширина комнаты, м, число').press('Enter')
  await expect(dialog.locator('.rack')).toHaveCount(4)
  await page.screenshot({ path: `e2e/shots/${info.project.name}-wizard.png` })
  await dialog.getByRole('button', { name: 'Готово' }).click()
  await expect(dialog).toHaveCount(0)
  await page.getByRole('button', { name: 'Опубликовать', exact: true }).click()
  // Сведения о новом плане приходят поздно: начатая карточка не должна из-за них закрыться
  await page.route(/\/spaces$/, async (route) => (await new Promise((done) => setTimeout(done, 1500)), route.continue()))
  await dialog.getByRole('button', { name: 'Опубликовать' }).click()
  const planRead = page.waitForResponse((r) => /\/maps\/[^/]+$/.test(r.url()))
  await expect(page.getByText('План опубликован')).toBeVisible()
  await page.getByRole('navigation').getByRole('button', { name: 'Предметы' }).click()
  await page.getByRole('button', { name: 'Добавить предмет' }).click()
  await dialog.getByLabel('Название', { exact: true }).fill('Молоток')
  await planRead
  await dialog.locator('[name=sku]').fill('H-1')
  await expect(dialog.getByLabel('Название', { exact: true })).toHaveValue('Молоток')
  await dialog.getByRole('button', { name: 'Сохранить' }).click()
  await page.getByRole('button', { name: 'Указать место' }).click()
  await dialog.getByLabel('Ячейка').selectOption({ index: 1 })
  await dialog.getByRole('button', { name: 'Подтвердить' }).click()
  await page.getByRole('button', { name: 'Показать путь' }).click()
  await expect(page.getByTestId('distance')).toBeVisible()
  expect(errors).toEqual([])
})
