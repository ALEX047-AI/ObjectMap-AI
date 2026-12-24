import { distance, rotate } from '../lib/geometry'
import type { Entity, XY } from '../lib/types'

const num = (v: unknown) => (typeof v === 'number' ? v : null)

export interface CellBox {
  id: string
  code: string
  points: XY[]
  z: number
  height: number
}

/** Объём ячейки из измеренных размеров стеллажа, секции, уровня и ячейки. Без любого из них объёма нет. */
export function cellBox(byId: ReadonlyMap<string, Entity>, id: string | null): CellBox | null {
  const cell = byId.get(id ?? '')
  const level = byId.get(cell?.parent_id ?? '')
  const section = byId.get(level?.parent_id ?? '')
  const rack = byId.get(section?.parent_id ?? '')
  if (cell?.kind !== 'cell' || !level || !section || rack?.geometry?.type !== 'box') return null
  const [offset, width, inner] = [num(section.props.offset_m), num(cell.props.width_m), num(cell.props.offset_m)]
  const [z, height] = [num(level.props.z_m), num(level.props.height_m)]
  if (offset === null || width === null || inner === null || z === null || height === null) return null
  const g = rack.geometry
  const left = -g.width / 2 + offset + inner
  const points = ([[left, -g.depth / 2], [left + width, -g.depth / 2], [left + width, g.depth / 2], [left, g.depth / 2]] as XY[]).map((p) => {
    const [x, y] = rotate(p, g.rotation)
    return [g.x + x, g.y + y] as XY
  })
  return { id: cell.id, code: cell.code, points, z, height }
}

export function rackOf(byId: ReadonlyMap<string, Entity>, id: string | null | undefined): Entity | null {
  let e = byId.get(id ?? '')
  while (e && e.kind !== 'rack') e = byId.get(e.parent_id ?? '')
  return e ?? null
}

/** Разбить ломаную на штрихи. Штрих продолжается через поворот, поэтому рисунок не сбивается на углах. */
export function dashes(line: XY[], dash: number, gap: number): [XY, XY][] {
  const result: [XY, XY][] = []
  let phase = 0
  for (let i = 1; i < line.length; i++) {
    const [a, b] = [line[i - 1]!, line[i]!]
    const length = distance(a, b)
    const at = (t: number): XY => [a[0] + ((b[0] - a[0]) * t) / length, a[1] + ((b[1] - a[1]) * t) / length]
    for (let t = 0; t < length - 1e-9; ) {
      const drawing = phase < dash
      const step = Math.min(length - t, (drawing ? dash : dash + gap) - phase)
      if (drawing) result.push([at(t), at(t + step)])
      t += step
      phase = (phase + step) % (dash + gap)
      if (dash + gap - phase < 1e-9) phase = 0
    }
  }
  return result
}
