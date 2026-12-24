import { expect, type APIRequestContext, type Page } from '@playwright/test'

export interface Entity { id: string; code: string; kind: string; geometry: { x: number; y: number } | null }
interface Space { id: string; name: string; profile: string }

/** Каждый сценарий работает в своём пространстве, скопированном из демонстрационного. */
export async function freshSpace(request: APIRequestContext, name: string, from = 'Технический склад'): Promise<string> {
  const { items } = (await (await request.get('/api/v1/spaces')).json()) as { items: Space[] }
  const source = items.find((s) => s.name === from)!
  const data = await (await request.get(`/api/v1/spaces/${source.id}/export`)).json()
  const response = await request.post('/api/v1/spaces/import', { data: { document: data, name } })
  expect(response.status(), await response.text()).toBe(201)
  return (await response.json()).space.id
}

/** Набрать запрос и дождаться ответа: до него в списке стоят прежние предметы, и нажатие пришлось бы на уходящую строку. */
export async function search(page: Page, text: string) {
  const answered = page.waitForResponse(/\/ask\?/)
  await page.getByLabel('Поиск предмета').fill(text)
  await answered
}

/** Точка холста по координатам карты в метрах. */
export async function at(page: Page, x: number, y: number) {
  const canvas = page.locator('.map-canvas:not(.preview *)')
  await expect(canvas.locator('svg')).toBeVisible()
  await expect(canvas).toHaveAttribute('data-ready', 'true')
  await canvas.scrollIntoViewIfNeeded()
  const box = (await canvas.boundingBox())!
  const [scale, cx, cy] = await canvas.evaluate((e: HTMLElement) => [e.dataset.scale, e.dataset.cx, e.dataset.cy].map(Number))
  return { x: box.x + box.width / 2 + (x - cx!) * scale!, y: box.y + box.height / 2 - (y - cy!) * scale! }
}

export async function clickAt(page: Page, x: number, y: number) {
  const p = await at(page, x, y)
  await page.mouse.click(p.x, p.y)
}

/** Середина прохода между двумя точками демонстрационного склада. */
export async function clickPassage(page: Page, request: APIRequestContext, spaceId: string, a: string, b: string) {
  const space = await (await request.get(`/api/v1/spaces/${spaceId}`)).json()
  const map = await (await request.get(`/api/v1/maps/${space.floors[0].active.id}`)).json()
  const entities: Entity[] = map.entities
  const [p, q] = [a, b].map((code) => entities.find((e) => e.code === code)!.geometry!)
  await clickAt(page, p!.x + (q!.x - p!.x) * 0.4, p!.y + (q!.y - p!.y) * 0.4)
}

/** Собирает ошибки страницы: сценарий не считается пройденным, если в консоли была ошибка. */
export function watchErrors(page: Page): string[] {
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(String(e)))
  page.on('console', (m) => m.type() === 'error' && !/status of (409|422)/.test(m.text()) && errors.push(m.text()))
  return errors
}
