import { expect, test } from '@playwright/test'
import { clickAt, freshSpace, type Entity, watchErrors } from './helpers'

test('маршрут на другой этаж: лестница, переключение этажей, обновление страницы', async ({ page, request }) => {
  const errors = watchErrors(page)
  const space = await freshSpace(request, 'Два этажа', 'Цех с антресолью')
  await page.goto(`/#/${space}/navigator`)
  const route = page.getByRole('region', { name: 'Маршрут' })
  const line = page.getByTestId('route')

  await page.getByLabel('Поиск предмета').fill('B-101')
  await page.getByRole('button', { name: /B-101/ }).click()
  await expect(route).toContainText('Перейдите по лестнице «Лестница» на другой этаж: Антресоль')
  await page.getByText('Подробнее').click()
  await expect(page.getByText('в расстояние не входят')).toBeVisible()
  const legs = page.getByRole('group', { name: 'Этажи маршрута' })
  await expect(legs.getByRole('button')).toHaveCount(2)
  await expect(page.locator('.rack.is-target')).toHaveCount(0)
  await expect(page.locator('.floor-link')).toHaveCount(2)
  const below = await line.getAttribute('data-path')

  // На втором этаже предмет, старт и длина те же, линия своя.
  const total = await page.getByTestId('distance').textContent()
  await legs.getByRole('button', { name: /Антресоль/ }).click()
  await expect(page.locator('.rack.is-target')).toHaveCount(1)
  await expect(line).not.toHaveAttribute('data-path', below!)
  await expect(page.getByTestId('distance')).toHaveText(total!)
  await page.getByRole('button', { name: 'Объём' }).click()
  await expect(page.locator('.scene')).toBeVisible()

  // Обновление страницы и выбор этажа в шапке ничего не теряют.
  await page.reload()
  await expect(page.locator('.rack.is-target')).toHaveCount(1)
  await page.getByRole('group', { name: 'Этаж', exact: true }).getByRole('button', { name: 'Цех' }).click()
  await expect(line).toHaveAttribute('data-path', below!)
  expect(errors).toEqual([])
})

test('редактор плана: лестница без пары даёт предупреждение', async ({ page, request }) => {
  const space = await freshSpace(request, 'Лестница без пары')
  await page.goto(`/#/${space}/studio`)
  await page.getByRole('button', { name: 'Изменить план' }).click()
  const { floors } = await (await request.get(`/api/v1/spaces/${space}`)).json()
  const map = await (await request.get(`/api/v1/maps/${floors[0].active.id}`)).json()
  const node = (map.entities as Entity[]).find((e) => e.code === 'N5')!.geometry!
  await clickAt(page, node.x, node.y)
  await page.getByLabel('Переход между этажами').selectOption('stairs')
  await expect(page.getByLabel('Обозначение перехода')).toHaveValue('Лестница')
  await expect(page.locator('.floor-link')).toHaveCount(1)
  await page.getByRole('button', { name: 'Сохранить' }).click()
  await expect(page.getByText(/нет на действующих картах других этажей/).first()).toBeVisible()
})
