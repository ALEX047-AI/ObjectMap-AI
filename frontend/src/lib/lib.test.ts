import { describe, expect, it } from 'vitest'
import { apply, contentOf, diff, freeCode, history, type Content, type History } from './draft'
import { plural } from './format'
import { boxCorners, fit, floorToPixel, gridStep, snap, toScreen, toWorld, zoomAt } from './geometry'
import { cellBox, dashes } from '../map/scene-model'
import type { Entity, MapDocument, Plan, Relation, XY } from './types'

const size = { width: 800, height: 600 }
const view = { cx: 3, cy: -2, scale: 37 }
const entity = (id: string, parent: string | null = null, x = 0): Entity => ({
  id, kind: 'route_node', code: id, name: '', parent_id: parent, geometry: { type: 'point', x, y: 0 }, props: {},
})
const relation = (id: string, a: string, b: string): Relation => ({ id, type: 'CONNECTED_TO', source_id: a, target_id: b, props: {} })
const content = (entities: Entity[], relations: Relation[] = []): Content =>
  contentOf({ entities, relations } as unknown as MapDocument)

describe('координаты', () => {
  it('экран и этаж взаимно обратны, ось y этажа направлена вверх', () => {
    const p: XY = [7.25, 4.5]
    const back = toWorld(view, size, toScreen(view, size, p))
    expect(back[0]).toBeCloseTo(p[0])
    expect(back[1]).toBeCloseTo(p[1])
    expect(toScreen(view, size, [0, 5])[1]).toBeLessThan(toScreen(view, size, [0, 1])[1])
  })
  it('масштабирование сохраняет точку под курсором', () => {
    const at: XY = [123, 456]
    const before = toWorld(view, size, at)
    const after = toWorld(zoomAt(view, size, at, 1.7), size, at)
    expect(after[0]).toBeCloseTo(before[0])
    expect(after[1]).toBeCloseTo(before[1])
  })
  it('поворот стеллажа совпадает с сервером: 270° направляет фронт влево', () => {
    const front = boxCorners({ x: 9.2, y: 0, width: 1.6, depth: 0.6, rotation: 270 }).slice(0, 2)
    for (const p of front) expect(p[0]).toBeCloseTo(8.9)
  })
  it('пиксель плана отсчитывается от верхнего края', () => {
    const plan: Plan = { media_id: '', width_px: 1000, height_px: 500, units_per_px: 0.02, origin: [0, 0], calibrated: true }
    const px = floorToPixel(plan, [2, 2])
    expect(px[0]).toBeCloseTo(100)
    expect(px[1]).toBeCloseTo(400)
  })
  it('сетка, привязка и вписывание', () => {
    expect(gridStep(100)).toBeCloseTo(0.5)
    expect(gridStep(1)).toBe(50)
    expect(snap([1.234, -0.06], 0.1)).toEqual([1.2, -0.1])
    const v = fit({ entities: [entity('a'), entity('b', null, 10)], version: { frame: { plan: null } } } as never, size)
    expect(v.cx).toBe(5)
  })
})

describe('черновик', () => {
  const base = content([entity('a'), entity('b', 'a'), entity('c', 'b'), entity('d')], [relation('r', 'c', 'd'), relation('s', 'd', 'd')])
  it('удаление уносит вложенные сущности и их связи', () => {
    const next = apply(base, [{ op: 'delete_entity', id: 'a' }])
    expect([...next.entities.keys()]).toEqual(['d'])
    expect([...next.relations.keys()]).toEqual(['s'])
  })
  it('diff воспроизводит изменения и пуст без них', () => {
    const next = apply(base, [{ op: 'delete_entity', id: 'b' }, { op: 'upsert_entity', entity: entity('e', null, 3) }])
    const replayed = apply(base, diff(base, next))
    expect([...replayed.entities.keys()].sort()).toEqual([...next.entities.keys()].sort())
    expect(diff(base, base)).toEqual([])
    const copy = structuredClone(entity('a'))
    expect(diff(base, apply(base, [{ op: 'upsert_entity', entity: copy }]))).toEqual([])
  })
  it('вынос точки из удаляемой зоны сохраняет её связи', () => {
    const start = content([entity('zone'), entity('n', 'zone'), entity('m')], [relation('r', 'n', 'm')])
    const next = apply(start, [{ op: 'upsert_entity', entity: entity('n') }, { op: 'delete_entity', id: 'zone' }])
    const replayed = apply(start, diff(start, next))
    expect([...replayed.entities.keys()].sort()).toEqual(['m', 'n'])
    expect([...replayed.relations.keys()]).toEqual(['r'])
  })
  it('отмена, повтор и сохранение', () => {
    let h: History = { base, past: [], now: base, future: [] }
    h = history(h, { type: 'edit', ops: [{ op: 'upsert_entity', entity: entity('a', null, 1) }] })
    h = history(h, { type: 'edit', merge: true, ops: [{ op: 'upsert_entity', entity: entity('a', null, 2) }] })
    expect(h.past).toHaveLength(1)
    h = history(h, { type: 'undo' })
    expect(diff(h.base, h.now)).toEqual([])
    h = history(h, { type: 'redo' })
    expect(diff(h.base, h.now)).toHaveLength(1)
    h = history(h, { type: 'saved', content: h.now })
    expect(diff(h.base, h.now)).toEqual([])
    h = history(h, { type: 'undo' }) // отмена после сохранения снова создаёт отличия
    expect(diff(h.base, h.now)).toHaveLength(1)
  })
  it('свободный код и склонение', () => {
    expect(freeCode(content([{ ...entity('x'), code: 'n1' }]), 'N', ['route_node'])).toBe('N2')
    expect([1, 3, 11, 25].map((n) => plural(n, 'место', 'места', 'мест'))).toEqual(['1 место', '3 места', '11 мест', '25 мест'])
  })
})

describe('объёмная модель', () => {
  const rack = (props: object): Entity[] => [
    { id: 'R', kind: 'rack', code: 'R', name: '', parent_id: null, geometry: { type: 'box', x: 5, y: 5, width: 2, depth: 1, rotation: 90 }, props: {} },
    { id: 'S', kind: 'section', code: 'S', name: '', parent_id: 'R', geometry: null, props: { offset_m: 0 } },
    { id: 'L', kind: 'level', code: 'L', name: '', parent_id: 'S', geometry: null, props: { z_m: 1, height_m: 0.5, ...props } },
    { id: 'C', kind: 'cell', code: 'C', name: '', parent_id: 'L', geometry: null, props: { offset_m: 1, width_m: 1 } },
  ]
  const byId = (list: Entity[]) => new Map(list.map((e) => [e.id, e]))
  it('ячейка повёрнутого стеллажа стоит на своём месте и высоте', () => {
    const box = cellBox(byId(rack({})), 'C')!
    expect([box.z, box.height]).toEqual([1, 0.5])
    const [xs, ys] = [box.points.map((p) => p[0]), box.points.map((p) => p[1])]
    expect([Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)].map((n) => Math.round(n * 1e6) / 1e6)).toEqual([4.5, 5.5, 5, 6])
  })
  it('без измеренной высоты объёма нет', () => expect(cellBox(byId(rack({ z_m: null })), 'C')).toBeNull())
  it('штрихи покрывают свою долю линии и переходят через угол', () => {
    const parts = dashes([[0, 0], [1, 0], [1, 1]], 0.3, 0.2)
    const drawn = parts.reduce((s, [a, b]) => s + Math.hypot(a[0] - b[0], a[1] - b[1]), 0)
    expect(drawn).toBeCloseTo(1.2)
    expect(parts.some(([a]) => a[0] === 1 && a[1] === 0)).toBe(true)
  })
})
