import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { freshSpace, watchErrors } from './helpers'

interface Address { text: string }

/** Снимок, на котором лежат метки ObjectMap: их печатает сам сервер, лист складывает браузер. */
async function photo(page: Page, request: APIRequestContext, space: string, ...subjects: string[]): Promise<Buffer> {
  const images = []
  for (const s of subjects) images.push((await (await request.get(`/api/v1/spaces/${space}/labels/${s}`)).body()).toString('base64'))
  const data = await page.evaluate(async (sources) => {
    const canvas = Object.assign(document.createElement('canvas'), { width: 1200, height: 700 })
    const g = canvas.getContext('2d')!
    g.fillStyle = '#c4bcae'
    g.fillRect(0, 0, 1200, 700)
    for (const [i, source] of sources.entries()) {
      const image = new Image()
      image.src = `data:image/png;base64,${source}`
      await image.decode()
      g.save()
      g.translate(300 + i * 560, 350)
      g.rotate(0.12)
      g.drawImage(image, -200, -200, 400, 400)
      g.restore()
    }
    return canvas.toDataURL('image/jpeg', 0.9).split(',')[1]!
  }, images)
  return Buffer.from(data, 'base64')
}

async function ids(request: APIRequestContext, space: string, sku: string, cell: string) {
  const found = await (await request.get(`/api/v1/search?space_id=${space}&q=${sku}`)).json()
  const map = await (await request.get(`/api/v1/maps/${(await (await request.get(`/api/v1/spaces/${space}`)).json()).floors[0].active.id}`)).json()
  const cellId = Object.entries(map.addresses as Record<string, Address>).find(([, a]) => a.text === cell)![0]
  return { product: found.items.find((p: { sku: string }) => p.sku === sku).id as string, cell: cellId }
}

test('фотография с метками: предложение, запись, подтверждение, новый маршрут', async ({ page, request }, info) => {
  const errors = watchErrors(page)
  const space = await freshSpace(request, 'Склад, метки')
  const { product, cell } = await ids(request, space, 'P-014', 'R1/S1/L1/C1')
  await page.goto(`/#/${space}/memory`)
  await page.getByRole('button', { name: 'Сообщить о предмете' }).click()
  const dialog = page.getByRole('dialog')
  const buffer = await photo(page, request, space, `product/${product}`, `cell/${cell}`)
  await dialog.getByLabel('Выбрать фото').setInputFiles({ name: 'полка.jpg', mimeType: 'image/jpeg', buffer })
  await expect(dialog.getByRole('region', { name: 'Прочитанные метки' })).toContainText('Краска красная')
  await expect(dialog.locator('.scan-preview polygon')).toHaveCount(2)
  await expect(dialog.getByLabel('Ячейка')).toHaveValue(cell)
  await page.screenshot({ path: `e2e/shots/${info.project.name}-scan.png` })
  await dialog.getByRole('button', { name: 'Отправить на проверку' }).click()
  await expect(dialog).toHaveCount(0)

  // До подтверждения адрес прежний.
  const before = await (await request.get(`/api/v1/products/${product}`)).json()
  expect(before.placements[0].address.text).toBe('R2/S1/L3/C4')
  await page.getByRole('button', { name: 'Проверить' }).click()
  await expect(dialog).toContainText('Место прочитано с метки ячейки')
  await dialog.getByRole('button', { name: 'Подтвердить', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  await page.goto(`/#/${space}/navigator?product=${product}`)
  await expect(page.getByRole('group', { name: 'Где лежит' })).toContainText('R1/S1/L1/C1')
  expect(errors).toEqual([])
})

test('две метки предметов: выбирает человек; снимок без метки ничего не утверждает', async ({ page, request }) => {
  const space = await freshSpace(request, 'Склад, выбор метки')
  const [a, b] = [await ids(request, space, 'P-014', 'R1/S1/L1/C1'), await ids(request, space, 'P-015', 'R1/S1/L1/C1')]
  await page.goto(`/#/${space}/memory`)
  await page.getByRole('button', { name: 'Сообщить о предмете' }).click()
  const dialog = page.getByRole('dialog')
  const save = dialog.getByRole('button', { name: 'Отправить на проверку' })
  const upload = async (...subjects: string[]) =>
    dialog.getByLabel('Выбрать фото').setInputFiles({ name: 'a.jpg', mimeType: 'image/jpeg', buffer: await photo(page, request, space, ...subjects) })
  await upload()
  await expect(dialog.getByText('Это не значит, что предмета нет')).toBeVisible()
  const again = () => dialog.getByRole('button', { name: 'Убрать снимок' }).click()
  await again()
  await upload(`product/${a.product}`, `product/${b.product}`)
  await expect(dialog.getByRole('radio')).toHaveCount(2)
  await expect(save).toBeDisabled()
  await dialog.getByRole('radio').nth(1).click()
  await expect(save).toBeEnabled()
  await again()
  await dialog.getByLabel('Выбрать фото').setInputFiles({ name: 'x.png', mimeType: 'image/png', buffer: Buffer.from('не картинка') })
  await expect(dialog.getByRole('alert')).toContainText('PNG и JPEG')
})

test('камера: метка из видеопотока попадает в форму, камера выключается', async ({ page, request }) => {
  const errors = watchErrors(page)
  const space = await freshSpace(request, 'Склад, камера')
  const { product } = await ids(request, space, 'P-014', 'R1/S1/L1/C1')
  await page.goto(`/#/${space}/memory`)
  const frame = (await photo(page, request, space, `product/${product}`)).toString('base64')
  // Настоящий MediaStream, но источник кадров — холст: физической камеры в испытании нет.
  await page.evaluate(async (source) => {
    const canvas = Object.assign(document.createElement('canvas'), { width: 1200, height: 700 })
    const image = new Image()
    image.src = `data:image/jpeg;base64,${source}`
    await image.decode()
    setInterval(() => canvas.getContext('2d')!.drawImage(image, 0, 0), 50)
    const stream = canvas.captureStream(20)
    Object.assign(window, { stream })
    navigator.mediaDevices.getUserMedia = () => Promise.resolve(stream)
  }, frame)
  await page.getByRole('button', { name: 'Сообщить о предмете' }).click()
  await page.getByRole('button', { name: 'Прочитать метку живой камерой' }).click()
  await expect(page.getByRole('region', { name: 'Прочитанные метки' })).toContainText('Краска красная')
  await expect(page.locator('video')).toHaveCount(0)
  expect(await page.evaluate(() => (window as unknown as { stream: MediaStream }).stream.getTracks().map((t) => t.readyState))).toEqual(['ended'])
  expect(errors).toEqual([])
})

test('камера запрещена: понятный отказ, фотография остаётся', async ({ page, request }) => {
  const space = await freshSpace(request, 'Склад, без камеры')
  await page.goto(`/#/${space}/memory`)
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('нет', 'NotAllowedError'))
  })
  await page.getByRole('button', { name: 'Сообщить о предмете' }).click()
  await page.getByRole('button', { name: 'Прочитать метку живой камерой' }).click()
  await expect(page.getByText('Доступ к камере не разрешён')).toBeVisible()
  await expect(page.getByLabel('Выбрать фото')).toBeVisible()
})

test('печать метки ячейки и товарный штрихкод', async ({ page, request }) => {
  const space = await freshSpace(request, 'Склад, печать')
  await page.goto(`/#/${space}/catalog`)
  await page.getByRole('button', { name: /Краска красная/ }).click()
  await page.getByRole('button', { name: 'Изменить' }).click()
  await page.getByLabel(/Штрихкоды товара/).fill('4006381333930')
  await page.getByRole('dialog').getByRole('button', { name: 'Сохранить' }).click()
  await expect(page.getByRole('alert')).toContainText('контрольная цифра')
  await page.getByLabel(/Штрихкоды товара/).fill('4006381333931')
  await page.getByRole('dialog').getByRole('button', { name: 'Сохранить' }).click()
  await expect(page.getByText('штрихкод 4006381333931')).toBeVisible()
  await page.getByRole('button', { name: 'Метка QR' }).click()
  await expect(page.getByRole('img', { name: 'QR-метка: Краска красная' })).toBeVisible()
})
