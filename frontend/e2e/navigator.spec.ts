import { expect, test, type Page } from '@playwright/test'
import { clickPassage, freshSpace, watchErrors } from './helpers'

test('главный сценарий: поиск, маршрут, закрытый проход, наблюдение, новый маршрут', async ({ page, request }) => {
  const errors = watchErrors(page)
  const space = await freshSpace(request, 'Сценарий')
  await page.goto(`/#/${space}/navigator`)
  const distance = page.getByTestId('distance')

  await page.getByLabel('Поиск предмета').fill('P-014')
  await page.getByRole('button', { name: /P-014/ }).click()
  await expect(distance).toHaveText('8 м')
  await expect(page.getByRole('group', { name: 'Где лежит' })).toContainText('R2/S1/L3/C4')
  await expect(page.locator('.rack.is-target')).toHaveCount(1)
  await expect(page.locator('polyline.route')).toHaveCount(1)

  // Закрываем проходы по одному: 8 → 10 → 12 → пути нет.
  for (const [a, b, result] of [['N2', 'A2', '10 м'], ['N3', 'A2', '12 м'], ['N5', 'A2', null]] as const) {
    await clickPassage(page, request, space, a, b)
    await page.getByLabel('Причина закрытия').fill('Ремонт пола')
    await page.getByRole('button', { name: 'Закрыть проход' }).click()
    if (result) await expect(distance).toHaveText(result)
    else await expect(distance).toHaveCount(0)
  }
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.locator('polyline.route')).toHaveCount(0)
  await page.getByRole('button', { name: 'Открыть проход' }).click()
  await expect(distance).toHaveText('12 м')

  // Наблюдение само по себе не меняет ни места, ни маршрута.
  await page.getByRole('button', { name: 'Предмет лежит не там' }).click()
  await page.getByRole('dialog').getByLabel('Ячейка').selectOption({ label: 'R1/S1/L1/C1' })
  await page.getByRole('button', { name: 'Отправить на проверку' }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('group', { name: 'Где лежит' })).toContainText('R2/S1/L3/C4')

  await page.getByRole('button', { name: /^История/ }).click()
  await page.getByRole('button', { name: 'Проверить' }).first().click()
  await expect(page.getByRole('dialog').getByLabel('Перенести сюда')).toBeChecked()
  await page.getByRole('button', { name: 'Подтвердить', exact: true }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)

  await page.getByRole('button', { name: 'Найти', exact: true }).click()
  await page.getByLabel('Поиск предмета').fill('P-014')
  await page.getByRole('button', { name: /P-014/ }).click()
  await expect(page.getByRole('group', { name: 'Где лежит' })).toContainText('R1/S1/L1/C1')

  await page.getByRole('button', { name: /^История/ }).click()
  await page.getByRole('button', { name: 'Что менялось' }).click()
  await expect(page.getByRole('row', { name: /R2\/S1\/L3\/C4.*R1\/S1\/L1\/C1/ })).toBeVisible()
  expect(errors).toEqual([])
})

const path = (page: Page, selector: string) => page.locator(selector).getAttribute('data-path')

test('старт с точки на карте: полная длина, одна линия на плане и в перспективе', async ({ page, request }, info) => {
  const errors = watchErrors(page)
  const space = await freshSpace(request, 'Мастерская, старт с точки')
  await page.goto(`/#/${space}/navigator`)
  await page.getByLabel('Поиск предмета').fill('P-014')
  await page.getByRole('button', { name: /P-014/ }).click()
  await page.getByLabel('Откуда идём').selectOption('')
  await expect(page.getByText('без этого путь не построить')).toBeVisible()
  await expect(page.getByTestId('distance')).toHaveCount(0)
  await page.getByRole('button', { name: 'Я здесь' }).click()
  await clickPassage(page, request, space, 'N2', 'A2')
  // N2–A2 длиной 4 м, человек стоит на 40 % пути: осталось 2,4 м, возвращаться к N2 не нужно.
  await expect(page.getByTestId('distance')).toHaveText('2,4 м')
  await expect(page.locator('.here')).toBeVisible()
  await page.getByText('Подробнее').click()
  await expect(page.getByText('Самое узкое место')).toBeVisible()
  const flat = await path(page, 'polyline.route')
  await page.screenshot({ path: `e2e/shots/${info.project.name}-point.png` })

  await page.getByRole('button', { name: 'Объём' }).click()
  await expect(page.locator('.scene canvas')).toBeVisible()
  expect(await path(page, '.scene')).toBe(flat)
  await page.screenshot({ path: `e2e/shots/${info.project.name}-3d.png` })
  await page.getByRole('button', { name: 'К цели' }).click()
  await page.screenshot({ path: `e2e/shots/${info.project.name}-3d-target.png` })
  await page.getByRole('button', { name: 'Сверху' }).click()
  await page.getByRole('button', { name: 'Общий вид' }).click()
  await page.locator('.scene').focus()
  await page.keyboard.press('Shift+ArrowLeft')
  expect(errors).toEqual([])
})

test('тележка шире человека: предупреждение и выбор профиля', async ({ page, request }) => {
  const space = await freshSpace(request, 'Склад, тележка')
  await page.goto(`/#/${space}/navigator`)
  await page.getByLabel('Поиск предмета').fill('P-014')
  await page.getByRole('button', { name: /P-014/ }).click()
  await page.getByText('Подробнее').click()
  await expect(page.getByText('нужно не меньше 0,3 м')).toBeVisible()
  await expect(page.getByText('Габариты движения приняты условно')).toBeVisible()
  await page.getByRole('button', { name: 'С тележкой' }).click()
  await expect(page.getByText('нужно не меньше 0,45 м')).toBeVisible()
  await expect(page.getByTestId('distance')).toHaveText('8 м')
})

test('без WebGL остаётся план и понятное сообщение', async ({ page, request }) => {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: unknown[]) {
      return kind.startsWith('webgl') ? null : (original as (...a: unknown[]) => unknown).call(this, kind, ...rest)
    } as typeof original
  })
  const space = await freshSpace(request, 'Склад без WebGL')
  await page.goto(`/#/${space}/navigator`)
  await page.getByLabel('Поиск предмета').fill('P-014')
  await page.getByRole('button', { name: /P-014/ }).click()
  await page.getByRole('button', { name: 'Объём' }).click()
  await expect(page.getByRole('alert')).toContainText('не поддерживает WebGL')
  await page.getByRole('group', { name: 'Вид карты' }).getByRole('button', { name: 'План' }).click()
  await expect(page.locator('polyline.route')).toHaveCount(1)
})

test('поиск с опечаткой и в чужой раскладке честно назван похожим', async ({ page, request }) => {
  const space = await freshSpace(request, 'Опечатки')
  await page.goto(`/#/${space}/navigator`)
  const search = page.getByLabel('Поиск предмета')
  await search.fill('гермитик')
  await expect(page.getByText('Точного совпадения нет. Похожие предметы')).toBeVisible()
  await expect(page.getByRole('button', { name: /K-402/ })).toBeVisible()
  await search.fill('rhfcrf')
  await expect(page.getByText('Показано по запросу «краска»')).toBeVisible()
  await search.fill('P-099')
  await expect(page.getByText(/нет ничего похожего/)).toBeVisible()
})
