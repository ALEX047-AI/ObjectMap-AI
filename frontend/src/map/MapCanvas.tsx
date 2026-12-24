import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react'
import { useMedia } from '../lib/api'
import { centre, distance, fit, gridStep, outline, planCorners, toScreen, toWorld, zoomAt, type Size, type View } from '../lib/geometry'
import type { Entity, MapDocument, Relation, Transition, XY } from '../lib/types'

export const LAYERS = [
  ['plan', 'План-подложка'],
  ['zones', 'Помещения и зоны'],
  ['walls', 'Стены'],
  ['obstacles', 'Препятствия'],
  ['racks', 'Стеллажи'],
  ['paths', 'Проходы и точки'],
  ['labels', 'Подписи'],
] as const
export type Layer = (typeof LAYERS)[number][0]
export type Layers = Record<Layer, boolean>
export const allLayers = Object.fromEntries(LAYERS.map(([id]) => [id, true])) as Layers

export interface Pointer {
  world: XY
  screen: XY
  target: string | null
  handle: number | null
  shift: boolean
}

interface Props {
  doc: Pick<MapDocument, 'version' | 'entities' | 'relations'>
  layers?: Layers
  selected?: string | null
  highlighted?: ReadonlySet<string>
  blocked?: ReadonlySet<string>
  route?: { polyline: XY[]; alternative?: XY[] | null; rest?: XY[][] } | null
  startId?: string | null
  targetId?: string | null
  crosshair?: boolean
  /** Спокойный вид для поиска: без сетки, подписаны только места с именем. */
  calm?: boolean
  /** Возвращает true, если инструмент забирает жест себе; иначе холст перемещает вид. */
  onDown?: (p: Pointer) => boolean
  onMove?: (p: Pointer) => void
  onUp?: (p: Pointer) => void
  onClick?: (p: Pointer) => void
  onDoubleClick?: () => void
  overlay?: (project: (p: XY) => XY, view: View) => ReactNode
  handles?: XY[]
  label: string
}

const CLICK_SLOP = 5

const DEFAULT_VIEW: View = { cx: 0, cy: 0, scale: 50 }

export function MapCanvas(props: Props) {
  const { doc, layers = allLayers, selected, highlighted, blocked, route, startId, targetId, label, calm } = props
  const host = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState<Size>({ width: 0, height: 0 })
  const [custom, setCustom] = useState<{ key: string; view: View } | null>(null)
  const [cursor, setCursor] = useState<XY | null>(null)
  const pointers = useRef(new Map<number, XY>())
  const gesture = useRef<{ start: XY; view: View; moved: boolean; owned: boolean; pinch: number } | null>(null)

  useEffect(() => {
    const element = host.current!
    const observer = new ResizeObserver(() => setSize({ width: element.clientWidth, height: element.clientHeight }))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // Вид подбирается заново только при открытии другой карты, а не при каждой правке.
  const key = `${doc.version.id}:${doc.version.frame.unit}`
  const initial = useRef<{ key: string; view: View } | null>(null)
  if (size.width && initial.current?.key !== `${key}:${size.width}x${size.height}`) {
    initial.current = { key: `${key}:${size.width}x${size.height}`, view: fit(doc as MapDocument, size) }
  }
  const view = custom?.key === key ? custom.view : (initial.current?.view ?? DEFAULT_VIEW)
  const setView = useCallback((next: View) => setCustom({ key, view: next }), [key])
  const project = useCallback((p: XY) => toScreen(view, size, p), [view, size])

  const state = useRef({ view, size, setView })
  useEffect(() => {
    state.current = { view, size, setView }
  })
  useEffect(() => {
    // Нативный обработчик: React регистрирует wheel пассивным, и страница прокручивалась бы вместе с картой.
    const element = host.current!
    const wheel = (event: WheelEvent) => {
      event.preventDefault()
      const box = element.getBoundingClientRect()
      const s = state.current
      s.setView(zoomAt(s.view, s.size, [event.clientX - box.left, event.clientY - box.top], Math.exp(-event.deltaY * 0.0015)))
    }
    element.addEventListener('wheel', wheel, { passive: false })
    return () => element.removeEventListener('wheel', wheel)
  }, [])

  const read = (event: ReactPointerEvent | React.MouseEvent): Pointer => {
    const box = host.current!.getBoundingClientRect()
    const screen: XY = [event.clientX - box.left, event.clientY - box.top]
    const element = document.elementFromPoint(event.clientX, event.clientY)
    const hit = element?.closest('[data-id]')
    const handle = element?.closest('[data-handle]')?.getAttribute('data-handle')
    return { screen, world: toWorld(view, size, screen), target: hit?.getAttribute('data-id') ?? null, handle: handle ? Number(handle) : null, shift: event.shiftKey }
  }

  const down = (event: ReactPointerEvent) => {
    const p = read(event)
    pointers.current.set(event.pointerId, p.screen)
    host.current!.setPointerCapture(event.pointerId)
    if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()] as [XY, XY]
      gesture.current = { start: centre([a, b]), view, moved: true, owned: false, pinch: distance(a, b) }
      return
    }
    const owned = event.button === 0 && (props.onDown?.(p) ?? false)
    gesture.current = { start: p.screen, view, moved: false, owned, pinch: 0 }
  }

  const move = (event: ReactPointerEvent) => {
    const p = read(event)
    setCursor(p.world)
    const g = gesture.current
    if (pointers.current.has(event.pointerId)) pointers.current.set(event.pointerId, p.screen)
    if (g?.pinch && pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()] as [XY, XY]
      const middle = centre([a, b])
      const zoomed = zoomAt(g.view, size, g.start, distance(a, b) / g.pinch)
      setView({ ...zoomed, cx: zoomed.cx - (middle[0] - g.start[0]) / zoomed.scale, cy: zoomed.cy + (middle[1] - g.start[1]) / zoomed.scale })
      return
    }
    if (g && !g.moved && distance(p.screen, g.start) > CLICK_SLOP) g.moved = true
    if (g?.moved && !g.owned && !g.pinch) {
      setView({ ...g.view, cx: g.view.cx - (p.screen[0] - g.start[0]) / g.view.scale, cy: g.view.cy + (p.screen[1] - g.start[1]) / g.view.scale })
      return
    }
    if (!g || g.moved) props.onMove?.(p)
  }

  const up = (event: ReactPointerEvent) => {
    const g = gesture.current
    pointers.current.delete(event.pointerId)
    if (pointers.current.size) return
    gesture.current = null
    if (!g || event.type === 'pointercancel') return
    const p = read(event)
    if (!g.moved && event.button === 0) props.onClick?.(p)
    else if (g.owned) props.onUp?.(p)
  }

  const keys = (event: React.KeyboardEvent) => {
    if (event.target !== host.current) return
    const pan = 60 / view.scale
    const middle: XY = [size.width / 2, size.height / 2]
    const next: Record<string, View> = {
      ArrowLeft: { ...view, cx: view.cx - pan },
      ArrowRight: { ...view, cx: view.cx + pan },
      ArrowUp: { ...view, cy: view.cy + pan },
      ArrowDown: { ...view, cy: view.cy - pan },
      '+': zoomAt(view, size, middle, 1.25),
      '=': zoomAt(view, size, middle, 1.25),
      '-': zoomAt(view, size, middle, 0.8),
      '0': fit(doc as MapDocument, size),
    }
    const target = event.ctrlKey || event.metaKey ? undefined : next[event.key]
    if (target) {
      event.preventDefault()
      setView(target)
    }
  }

  const byId = useMemo(() => new Map(doc.entities.map((e) => [e.id, e])), [doc.entities])
  const plan = doc.version.frame.plan
  const image = useMedia(layers.plan ? plan?.media_id : null)
  const metric = doc.version.frame.unit === 'm'
  const line = (points: XY[]) => points.map((p) => project(p).map((n) => n.toFixed(2)).join(',')).join(' ')
  const mark = (id: string) => `${selected === id ? ' is-selected' : ''}${highlighted?.has(id) ? ' is-marked' : ''}`
  const middle: XY = [size.width / 2, size.height / 2]
  /** 100 % — вся карта в окне. */
  const percent = initial.current ? Math.round((view.scale / initial.current.view.scale) * 100) : 100

  const shape = (e: Entity) => {
    if (!e.geometry) return null
    const points = outline(e.geometry)
    if (e.geometry.type === 'polyline') {
      const width = Math.max(e.geometry.thickness * view.scale, 2)
      return (
        <g key={e.id} data-id={e.id} className={`wall${mark(e.id)}`}>
          <polyline points={line(points)} className="hit" />
          <polyline points={line(points)} strokeWidth={width} className="body" />
        </g>
      )
    }
    const target = e.id === targetId ? ' is-target' : ''
    return (
      <g key={e.id} data-id={e.id} className={`${e.kind}${mark(e.id)}${target}`}>
        <polygon points={line(points)} />
        {e.kind === 'rack' && <polyline points={line(points.slice(0, 2))} className="front" />}
        {layers.labels && <Label at={e.kind === 'zone' ? corner(points) : centre(points)} project={project} text={e.kind === 'zone' ? e.name || e.code : e.code} zone={e.kind === 'zone'} />}
      </g>
    )
  }

  const of = (...kinds: Entity['kind'][]) => doc.entities.filter((e) => kinds.includes(e.kind))
  const edge = (r: Relation) => {
    const [a, b] = [byId.get(r.source_id), byId.get(r.target_id)]
    if (a?.geometry?.type !== 'point' || b?.geometry?.type !== 'point') return null
    const points: XY[] = [[a.geometry.x, a.geometry.y], ...((r.props.via as XY[]) ?? []), [b.geometry.x, b.geometry.y]]
    const closed = blocked?.has(r.id)
    const [x, y] = project(points.length === 2 ? centre(points) : points[Math.floor(points.length / 2)]!)
    return (
      <g key={r.id} data-id={r.id} className={`edge${closed ? ' is-blocked' : ''}${mark(r.id)}`}>
        <polyline points={line(points)} className="hit" />
        <polyline points={line(points)} className="body" />
        {r.props.direction === 'forward' && <polyline points={line(points)} className="arrow" markerMid="url(#arrow)" markerEnd="url(#arrow)" />}
        {closed && <path d={`M${x - 7} ${y - 7}l14 14m0-14l-14 14`} className="cross" />}
      </g>
    )
  }

  const caption = (e: Entity) => (startId === e.id ? (e.name && !/вход/i.test(e.name) ? `Вы здесь: ${e.name}` : e.name || 'Вы здесь') : e.name || e.code)
  // На маленьком экране подписи налезают друг на друга: остаются старт, выбранная точка и те, что поместились.
  const named = new Set<string>()
  if (layers.labels) {
    const taken: XY[][] = []
    const nodes = of('route_node', 'access_point').filter((e) => e.geometry?.type === 'point' && !(calm && !e.name && e.id !== startId))
    for (const e of nodes.sort((a, b) => Number(b.id === startId || b.id === selected) - Number(a.id === startId || a.id === selected))) {
      if (e.geometry?.type !== 'point') continue
      const [x, y] = project([e.geometry.x, e.geometry.y])
      const half = caption(e).length * 3.8 + 4
      if (taken.some(([a, b]) => x - half < b![0] && x + half > a![0] && y - 8 < b![1] && y + 8 > a![1])) continue
      taken.push([[x - half, y - 8], [x + half, y + 8]])
      named.add(e.id)
    }
  }

  return (
    <div
      ref={host}
      className={`map-canvas${props.crosshair ? ' is-drawing' : ''}${calm ? ' is-calm' : ''}`}
      tabIndex={0}
      role="application"
      aria-label={`${label}. Стрелки перемещают карту, плюс и минус меняют масштаб, 0 показывает всё`}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={up}
      onPointerLeave={() => setCursor(null)}
      onDoubleClick={props.onDoubleClick}
      onKeyDown={keys}
      data-ready={size.width > 0} data-scale={view.scale}
      data-cx={view.cx}
      data-cy={view.cy}
    >
      {size.width > 0 && (
        <svg width={size.width} height={size.height}>
          <defs>
            <marker id="arrow" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="8" markerHeight="8" orient="auto">
              <path d="M0 0L8 4L0 8z" />
            </marker>
          </defs>
          {!calm && <Grid view={view} size={size} project={project} />}
          {plan && image && layers.plan && <PlanImage url={image} plan={plan} project={project} scale={view.scale} />}
          {layers.zones && of('zone').map(shape)}
          {layers.obstacles && of('obstacle').map(shape)}
          {layers.racks && of('rack').map(shape)}
          {layers.walls && of('wall').map(shape)}
          {layers.paths && doc.relations.filter((r) => r.type === 'CONNECTED_TO').map(edge)}
          {route?.rest?.map((points, i) => <polyline key={i} points={line(points)} className="route-rest" />)}
          {route?.alternative && <polyline points={line(route.alternative)} className="route-alternative" />}
          {route && route.polyline.length > 1 && (
            <>
              <polyline points={line(route.polyline)} className="route-halo" />
              <polyline points={line(route.polyline)} className="route" data-testid="route" data-path={JSON.stringify(route.polyline)} />
            </>
          )}
          {layers.paths &&
            of('route_node', 'access_point').map((e) => {
              if (e.geometry?.type !== 'point') return null
              const [x, y] = project([e.geometry.x, e.geometry.y])
              const access = e.kind === 'access_point'
              // Человеку, который ищет предмет, безымянные точки сети ничего не говорят.
              if (calm && startId !== e.id && (access || !e.name) && !e.props.transition) return null
              const transition = (e.props.transition as Transition | undefined)?.type
              return (
                <g key={e.id} data-id={e.id} className={`node ${e.kind}${mark(e.id)}${startId === e.id ? ' is-start' : ''}`}>
                  <circle cx={x} cy={y} r={16} className="hit" />
                  {access ? <rect x={x - 6} y={y - 6} width={12} height={12} transform={`rotate(45 ${x} ${y})`} className="body" /> : <circle cx={x} cy={y} r={6} className="body" />}
                  {transition && (
                    <g className="floor-link" transform={`translate(${x + 10} ${y - 24})`}>
                      <title>{transition === 'stairs' ? 'Лестница на другой этаж' : 'Лифт на другой этаж'}</title>
                      <rect width={18} height={18} rx={2} />
                      <path d={transition === 'stairs' ? 'M3 14h4v-3h3v-3h3V5h2' : 'M5.5 8L9 4l3.5 4M5.5 10L9 14l3.5-4'} />
                    </g>
                  )}
                  {named.has(e.id) && <text x={x} y={y + 22}>{caption(e)}</text>}
                </g>
              )
            })}
          {props.handles?.map((h, i) => {
            const [x, y] = project(h)
            return <rect key={i} data-handle={i} x={x - 6} y={y - 6} width={12} height={12} className="handle" />
          })}
          {props.overlay?.(project, view)}
        </svg>
      )}
      <div className="map-zoom" onPointerDown={(e) => e.stopPropagation()} onPointerUp={(e) => e.stopPropagation()}>
        <button type="button" onClick={() => setView(zoomAt(view, size, middle, 1.4))} aria-label="Приблизить">+</button>
        <button type="button" onClick={() => setView(zoomAt(view, size, middle, 1 / 1.4))} aria-label="Отдалить">−</button>
        <button type="button" onClick={() => setView(fit(doc as MapDocument, size))} aria-label={`Показать всю карту, сейчас масштаб ${percent} %`} title="Показать всю карту">{percent}%</button>
      </div>
      <ScaleBar scale={view.scale} metric={metric} cursor={cursor} />
    </div>
  )
}

const corner = (points: XY[]): XY => [Math.min(...points.map((p) => p[0])), Math.max(...points.map((p) => p[1]))]

function Label({ at, project, text, zone }: { at: XY; project: (p: XY) => XY; text: string; zone: boolean }) {
  const [x, y] = project(at)
  return zone ? <text x={x + 12} y={y + 24} className="zone-label">{text}</text> : <text x={x} y={y + 5}>{text}</text>
}

function PlanImage({ url, plan, project, scale }: { url: string; plan: NonNullable<MapDocument['version']['frame']['plan']>; project: (p: XY) => XY; scale: number }) {
  const c = planCorners(plan)
  const [x, y] = project([c.left, c.bottom + c.height])
  return <image href={url} x={x} y={y} width={c.width * scale} height={c.height * scale} className="plan" preserveAspectRatio="none" />
}

function Grid({ view, size, project }: { view: View; size: Size; project: (p: XY) => XY }) {
  const step = gridStep(view.scale)
  const [left, top] = toWorld(view, size, [0, 0])
  const [right, bottom] = toWorld(view, size, [size.width, size.height])
  const lines: ReactNode[] = []
  for (let i = Math.ceil(left / step); i * step <= right; i++) {
    const [x] = project([i * step, 0])
    lines.push(<line key={`x${i}`} x1={x} x2={x} y1={0} y2={size.height} className={i % 5 ? '' : 'major'} />)
  }
  for (let i = Math.ceil(bottom / step); i * step <= top; i++) {
    const [, y] = project([0, i * step])
    lines.push(<line key={`y${i}`} y1={y} y2={y} x1={0} x2={size.width} className={i % 5 ? '' : 'major'} />)
  }
  return <g className="grid">{lines}</g>
}

function ScaleBar({ scale, metric, cursor }: { scale: number; metric: boolean; cursor: XY | null }) {
  const step = gridStep(scale, 80)
  const unit = metric ? 'м' : 'пкс'
  return (
    <div className="map-scale" aria-hidden="true">
      <span className="bar" style={{ width: step * scale }} />
      <span>{step.toLocaleString('ru-RU')} {unit}</span>
      {cursor && <span className="coords">{cursor.map((n) => n.toFixed(metric ? 2 : 0)).join('; ')}</span>}
    </div>
  )
}
