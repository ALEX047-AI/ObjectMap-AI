import type { Entity, Geometry, MapDocument, Plan, XY } from './types'

/** Экран: x вправо, y вниз. Этаж: x вправо, y вверх. */
export interface View {
  cx: number
  cy: number
  scale: number
}
export interface Size {
  width: number
  height: number
}

export const toScreen = (v: View, s: Size, [x, y]: XY): XY => [(x - v.cx) * v.scale + s.width / 2, s.height / 2 - (y - v.cy) * v.scale]
export const toWorld = (v: View, s: Size, [x, y]: XY): XY => [(x - s.width / 2) / v.scale + v.cx, (s.height / 2 - y) / v.scale + v.cy]

export function zoomAt(v: View, s: Size, at: XY, factor: number): View {
  const scale = Math.min(4000, Math.max(0.02, v.scale * factor))
  const [wx, wy] = toWorld(v, s, at)
  return { scale, cx: wx - (at[0] - s.width / 2) / scale, cy: wy + (at[1] - s.height / 2) / scale }
}

export const distance = (a: XY, b: XY) => Math.hypot(a[0] - b[0], a[1] - b[1])
export const snap = (p: XY, step: number): XY => (step > 0 ? [round(Math.round(p[0] / step) * step), round(Math.round(p[1] / step) * step)] : p)
export const round = (n: number) => Math.round(n * 1e4) / 1e4

export function rotate([x, y]: XY, degrees: number): XY {
  const a = (degrees * Math.PI) / 180
  return [x * Math.cos(a) - y * Math.sin(a), x * Math.sin(a) + y * Math.cos(a)]
}

export function boxCorners(g: { x: number; y: number; width: number; depth: number; rotation: number }): XY[] {
  const [w, d] = [g.width / 2, g.depth / 2]
  return ([[-w, -d], [w, -d], [w, d], [-w, d]] as XY[]).map((p) => {
    const [x, y] = rotate(p, g.rotation)
    return [g.x + x, g.y + y]
  })
}

export function outline(g: Geometry): XY[] {
  if (g.type === 'point') return [[g.x, g.y]]
  return g.type === 'box' ? boxCorners(g) : g.points
}

export function centre(points: XY[]): XY {
  return [points.reduce((s, p) => s + p[0], 0) / points.length, points.reduce((s, p) => s + p[1], 0) / points.length]
}

export function moved(g: Geometry, dx: number, dy: number): Geometry {
  if (g.type === 'point' || g.type === 'box') return { ...g, x: round(g.x + dx), y: round(g.y + dy) }
  return { ...g, points: g.points.map(([x, y]) => [round(x + dx), round(y + dy)] as XY) }
}

export function planCorners(plan: Plan): { left: number; bottom: number; width: number; height: number } {
  return { left: plan.origin[0], bottom: plan.origin[1], width: plan.width_px * plan.units_per_px, height: plan.height_px * plan.units_per_px }
}

export const floorToPixel = (plan: Plan, [x, y]: XY): XY => [
  (x - plan.origin[0]) / plan.units_per_px,
  plan.height_px - (y - plan.origin[1]) / plan.units_per_px,
]

export function bounds(entities: Entity[], plan: Plan | null): [XY, XY] {
  const points = entities.flatMap((e) => (e.geometry ? outline(e.geometry) : []))
  if (plan) {
    const c = planCorners(plan)
    points.push([c.left, c.bottom], [c.left + c.width, c.bottom + c.height])
  }
  if (!points.length) return [[0, 0], [10, 6]]
  const xs = points.map((p) => p[0])
  const ys = points.map((p) => p[1])
  return [[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]]
}

export function fit(doc: Pick<MapDocument, 'entities' | 'version'>, s: Size): View {
  const [[x0, y0], [x1, y1]] = bounds(doc.entities, doc.version.frame.plan)
  const margin = Math.min(56, Math.min(s.width, s.height) * 0.09)
  const scale = Math.min((s.width - margin * 2) / Math.max(x1 - x0, 1), (s.height - margin * 2) / Math.max(y1 - y0, 1))
  return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, scale: Math.max(0.02, scale) }
}

/** Шаг сетки из ряда 1–2–5, при котором линии не ближе указанного числа пикселей. */
export function gridStep(scale: number, minPx = 28): number {
  const raw = minPx / scale
  const power = 10 ** Math.floor(Math.log10(raw))
  return [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw - 1e-12) ?? 10 * power
}
