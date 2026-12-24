import { expect, test } from '@playwright/test'
import { search } from './helpers'
import { readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

test.use({ baseURL: 'http://127.0.0.1:8124' })
const token = (name: 'admin' | 'viewer') => (JSON.parse(readFileSync(join(tmpdir(), 'objectmap-e2e-tokens.json'), 'utf8')) as Record<string, string>)[name]!

test('вход по токену: наблюдатель видит своё пространство и не может менять', async ({ page }) => {
  await page.goto('/')
  await page.locator('[name=secret]').fill('неверный')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('alert')).toBeVisible()
  await page.locator('[name=secret]').fill(token('viewer'))
  await page.keyboard.press('Enter')
  await expect(page.locator('button.space')).toHaveCount(1) // только разрешённое помещение
  await page.getByRole('button', { name: /Технический склад/ }).click()
  await search(page, 'P-014')
  await page.getByRole('button', { name: /P-014/ }).click()
  await expect(page.getByTestId('distance')).toHaveText('8 м')
  await expect(page.getByRole('button', { name: 'Предмет лежит не там' })).toHaveCount(0)
  await page.getByRole('navigation').getByRole('button', { name: 'План' }).click()
  await expect(page.getByText('Нужны права администратора')).toBeVisible()
  await page.getByRole('button', { name: 'Предметы', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Добавить предмет' })).toHaveCount(0)
})

test('вход по токену: администратор видит все пространства', async ({ page }) => {
  await page.goto('/')
  await page.locator('[name=secret]').fill(token('admin'))
  await page.keyboard.press('Enter')
  await expect(page.locator('button.space')).toHaveCount(3)
  await expect(page.getByRole('button', { name: 'Новое помещение' })).toBeVisible()
})
