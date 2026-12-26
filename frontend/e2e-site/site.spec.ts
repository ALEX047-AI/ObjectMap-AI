import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import { watchErrors } from '../e2e/helpers'

const open = async (page: Page, space = 'Технический склад') => {
  await page.goto('./')
  await page.getByRole('button', { name: new RegExp(space) }).first().click()
  await expect(page.getByLabel('Поиск предмета')).toBeVisible()
}

/** Картинка с экрана на другом фоне, мельче и под углом: так её увидела бы камера. */
const shot = (page: Page, selector: string, turn: number) =>
  page.locator(selector).first().evaluate(async (element, angle) => {
    const image = element as HTMLImageElement
    await image.decode()
    const canvas = Object.assign(document.createElement('canvas'), { width: 1200, height: 900 })
    const g = canvas.getContext('2d')!
    g.fillStyle = '#b9a98f'
    g.fillRect(0, 0, 1200, 900)
    g.translate(600, 450)
    g.rotate(angle)
    const height = (560 * image.naturalHeight) / image.naturalWidth
    g.drawImage(image, -280, -height / 2, 560, height)
    return canvas.toDataURL('image/jpeg', 0.9).split(',')[1]!
  }, turn)

/** Файл сайта и картинки из памяти страницы разрешены, любое другое обращение значило бы, что данные уходят наружу. */
function watchOutside(page: Page): string[] {
  const outside: string[] = []
  page.on('request', (r) => {
    if (!r.url().startsWith('http://127.0.0.1:8130/') && !/^(blob|data):/.test(r.url())) outside.push(r.url())
  })
  return outside
}

const lookFor = async (page: Page, picture: string) => {
  await page.getByRole('navigation').getByRole('button', { name: 'Предметы' }).click()
  await page.getByRole('navigation').getByRole('button', { name: 'Найти' }).click()
  await page.getByRole('button', { name: 'По фото' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Выбрать фото').setInputFiles({ name: 'a.jpg', mimeType: 'image/jpeg', buffer: Buffer.from(picture, 'base64') })
  return dialog
}

test('поиск, путь, своя запись; всё остаётся после перезагрузки', async ({ page }, info) => {
  const errors = watchErrors(page)
  const outside = watchOutside(page)
  await open(page)
  await page.getByLabel('Поиск предмета').fill('красная краска')
  await page.getByRole('button', { name: /P-014/ }).click()
  await expect(page.getByTestId('distance')).toHaveText('8 м')
  await expect(page.locator('polyline.route')).toHaveCount(1)
  await page.screenshot({ path: `e2e/shots/site-${info.project.name}.png` })

  await page.getByRole('navigation').getByRole('button', { name: 'Предметы' }).click()
  await page.getByRole('button', { name: 'Добавить предмет' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Название', { exact: true }).fill('Молоток с синей ручкой')
  await dialog.getByLabel('Артикул').fill('M-1')
  await dialog.getByRole('button', { name: /Сохранить|Добавить/ }).click()
  await expect(dialog).toHaveCount(0)
  expect(errors).toEqual([])
  await page.reload()
  errors.length = 0 // Firefox иногда сообщает об ошибке программы, которую перезагрузка остановила на полуслове
  await expect(page.getByText('Молоток с синей ручкой').first()).toBeVisible()
  expect(errors).toEqual([])
  expect(outside).toEqual([])
})

test('предмет узнаётся по фото и по напечатанной метке', async ({ page }) => {
  const errors = watchErrors(page)
  const outside = watchOutside(page)
  await open(page)
  await page.getByLabel('Поиск предмета').fill('красная краска')
  await page.getByRole('button', { name: /P-014/ }).click()
  await expect(page.locator('.panel img').first()).toBeVisible()
  let dialog = await lookFor(page, await shot(page, '.panel img', 0.35))
  await dialog.getByRole('button', { name: /Краска красная/ }).click()
  await expect(page.getByTestId('distance')).toHaveText('8 м')

  await page.getByRole('navigation').getByRole('button', { name: 'Предметы' }).click()
  await page.getByRole('button', { name: /Краска красная/ }).click()
  await page.getByRole('button', { name: 'Метка QR' }).first().click()
  await expect(page.getByRole('dialog').locator('img')).toBeVisible()
  const label = await shot(page, '[role=dialog] img, dialog img', 0.12)
  await page.keyboard.press('Escape')
  dialog = await lookFor(page, label)
  await expect(dialog).toContainText('Прочитана метка')
  await expect(dialog.getByRole('button', { name: /Краска красная/ })).toBeVisible()
  expect(errors).toEqual([])
  expect(outside).toEqual([])
})

test('вторая вкладка не портит данные первой, а копия базы скачивается', async ({ page, context }) => {
  await open(page)
  const second = await context.newPage()
  await second.goto('./')
  await expect(second.getByRole('alert')).toContainText('уже открыт в другой вкладке')
  await second.close()
  await page.getByRole('navigation').getByRole('button', { name: 'Настройки' }).click()
  const file = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Скачать копию всех помещений' }).click()
  expect((await file).suggestedFilename()).toBe('objectmap-copy.zip')
  await expect(page.getByText('Работает внутри этой вкладки, без сервера')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Телефон' })).toHaveCount(0)
})

test('копия возвращает прежние помещения, а чужой файл ничего не меняет', async ({ page }) => {
  const settings = async () => {
    await page.getByRole('navigation').getByRole('button', { name: 'Настройки' }).click()
    await page.getByText('Вернуть копию').click()
  }
  await open(page)
  await settings()
  await page.getByLabel('Файл копии').setInputFiles({ name: 'чужой.zip', mimeType: 'application/zip', buffer: Buffer.from('не архив') })
  await expect(page.getByRole('alert').filter({ hasText: 'не похож на копию' })).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Скачать копию всех помещений' }).click()
  const copy = await (await download).path()

  await page.goto('./#/')
  await page.getByRole('button', { name: 'Новое помещение' }).first().click()
  await page.getByLabel('Название').fill('Лишняя комната')
  await page.getByRole('button', { name: 'Создать' }).click()
  await expect(page.getByText('Лишняя комната').first()).toBeAttached()

  await settings()
  await page.getByLabel('Файл копии').setInputFiles({ name: 'objectmap-copy.zip', mimeType: 'application/zip', buffer: await readFile(copy) })
  await expect(page.getByRole('button', { name: /Технический склад/ }).first()).toBeVisible()
  await expect(page.getByText('Лишняя комната')).toHaveCount(0)
  await page.reload()
  await expect(page.getByRole('button', { name: /Технический склад/ }).first()).toBeVisible()
  await expect(page.getByText('Лишняя комната')).toHaveCount(0)
})

test('без интернета сайт открывается со второго раза', async ({ page, context }, info) => {
  test.skip(info.project.name === 'safari', 'движок Safari в Playwright не отключает сеть для уже открытого сайта')
  await open(page)
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready
  })
  await page.reload()
  await expect(page.getByLabel('Поиск предмета')).toBeVisible()
  await context.setOffline(true)
  await page.reload()
  await expect(page.getByLabel('Поиск предмета')).toBeVisible()
  await page.getByLabel('Поиск предмета').fill('красная краска')
  await expect(page.getByRole('button', { name: /P-014/ })).toBeVisible()
})
