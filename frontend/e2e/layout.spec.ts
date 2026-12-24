import { expect, test } from '@playwright/test'
import { freshSpace, watchErrors } from './helpers'

const SCREENS = ['navigator', 'studio', 'catalog', 'memory', 'analytics', 'settings']

for (const theme of ['light', 'dark'] as const) {
  test(`экраны открываются без ошибок и не шире окна: ${theme}`, async ({ page, request }, info) => {
    const errors = watchErrors(page)
    const space = await freshSpace(request, 'Склад мастерской')
    await page.addInitScript((t) => localStorage.setItem('objectmap.theme', t), theme)
    for (const screen of SCREENS) {
      await page.goto(`/#/${space}/${screen}`)
      await expect(page.locator('.loading')).toHaveCount(0)
      if (screen === 'studio') {
        const open = page.getByRole('button', { name: 'Изменить план' })
        if (await open.isVisible()) await open.click()
        await expect(page.getByTestId('dirty')).toBeVisible()
      }
      if (screen === 'navigator') {
        await page.getByLabel('Поиск предмета').fill('P-014')
        await page.getByRole('button', { name: /P-014/ }).click()
        await expect(page.getByTestId('distance')).toBeVisible()
      }
      await page.waitForLoadState('networkidle')
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
      expect(overflow, screen).toBeLessThanOrEqual(0)
      await page.screenshot({ path: `e2e/shots/${info.project.name}-${theme}-${screen}.png` })
    }
    expect(errors).toEqual([])
  })
}
