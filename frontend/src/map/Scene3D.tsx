import { useEffect, useMemo, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { bounds, centre, outline } from '../lib/geometry'
import type { Entity, MapDocument, XY } from '../lib/types'
import { cellBox, dashes, rackOf } from './scene-model'

/** Условная высота для тел без измеренной высоты. Такие тела рисуются каркасом. */
const PLACEHOLDER_HEIGHT = 0.4
/** Ближе этого расстояния (м) подписываются ячейки стеллажа с целью. */
const CELL_LABELS_NEAR = 6

interface Props {
  doc: MapDocument
  /** Полная линия от места, где стоит человек: та же, что на плане. */
  route: XY[] | null
  alternative?: XY[] | null
  /** Подпись конца линии: на промежуточном этаже это переход, а не цель. */
  goalLabel?: string
  startLabel?: string
  start?: XY | null
  targetCellId: string | null
  onPickRack?: (id: string) => void
}
interface Camera {
  overview: () => void
  target: () => void
  top: () => void
}

const measured = (e: Entity) => (typeof e.props.height_m === 'number' ? e.props.height_m : null)

/** Перспективный вид из тех же данных USG. Высоты берутся только из измерений. */
export default function Scene3D({ doc, route, alternative = null, start = null, goalLabel = 'Финиш', startLabel = 'Старт', targetCellId, onPickRack }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const camera = useRef<Camera | null>(null)
  // Поворот камеры сохраняется, когда маршрут пересчитан, и сбрасывается на другой карте.
  const pose = useRef<{ map: string; position: THREE.Vector3; target: THREE.Vector3 } | null>(null)
  const pick = useRef(onPickRack)
  useEffect(() => {
    pick.current = onPickRack
  })
  const [failed, setFailed] = useState(false)
  const byId = useMemo(() => new Map(doc.entities.map((e) => [e.id, e])), [doc.entities])
  const unknown = doc.entities.filter((e) => ['rack', 'wall', 'obstacle'].includes(e.kind) && (measured(e) === null || !e.geometry))
  const targetRack = rackOf(byId, targetCellId)
  const noCell = targetCellId !== null && !cellBox(byId, targetCellId)

  useEffect(() => {
    const element = host.current!
    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true })
    } catch {
      setFailed(true)
      return
    }
    const css = getComputedStyle(element)
    const colour = (name: string) => new THREE.Color(css.getPropertyValue(name).trim())
    const scene = new THREE.Scene()
    scene.background = colour('--map')
    const garbage: { dispose(): void }[] = [renderer]
    const keep = <T extends { dispose(): void }>(x: T) => (garbage.push(x), x)
    const solid = (name: string, opacity = 1) => keep(new THREE.MeshLambertMaterial({ color: colour(name), transparent: opacity < 1, opacity, depthWrite: opacity === 1, side: THREE.DoubleSide }))
    const flat = (name: string, options: THREE.MeshBasicMaterialParameters = {}) => keep(new THREE.MeshBasicMaterial({ color: colour(name), ...options }))
    const ink = keep(new THREE.LineBasicMaterial({ color: colour('--ink-2') }))
    const thin = keep(new THREE.LineBasicMaterial({ color: colour('--rack-line'), transparent: true, opacity: 0.55 }))

    const [[x0, y0], [x1, y1]] = bounds(doc.entities, null)
    const span = Math.max(x1 - x0, y1 - y0, 4)
    // У плана без масштаба координаты в пикселях: толщина линий берётся от размера помещения.
    const unit = doc.version.frame.unit === 'm' ? 1 : span / 12

    // Этаж (x, y, z) → сцена (x, z, −y): y в three.js направлен вверх.
    const at = ([x, y]: XY, z = 0) => new THREE.Vector3(x, z, -y)
    const extrude = (points: XY[], z: number, height: number, material: THREE.Material | null, line: THREE.Material | null = ink) => {
      const shape = new THREE.Shape(points.map(([x, y]) => new THREE.Vector2(x, y)))
      const geometry = keep(new THREE.ExtrudeGeometry(shape, { depth: height, bevelEnabled: false }))
      const group = new THREE.Group()
      if (material) group.add(new THREE.Mesh(geometry, material))
      if (line) group.add(new THREE.LineSegments(keep(new THREE.EdgesGeometry(geometry)), line))
      group.rotation.x = -Math.PI / 2
      group.position.y = z
      scene.add(group)
      return group
    }
    const label = (text: string, position: THREE.Vector3, name: string, size = 1) => {
      const canvas = document.createElement('canvas')
      const pen = canvas.getContext('2d')!
      const font = `600 44px ${css.fontFamily}`
      pen.font = font
      canvas.width = Math.ceil(pen.measureText(text).width) + 36
      canvas.height = 68
      pen.font = font
      pen.fillStyle = css.getPropertyValue('--surface').trim()
      pen.strokeStyle = css.getPropertyValue(name).trim()
      pen.lineWidth = 4
      pen.beginPath()
      pen.roundRect(2, 2, canvas.width - 4, canvas.height - 4, 12)
      pen.fill()
      pen.stroke()
      pen.fillStyle = pen.strokeStyle
      pen.textBaseline = 'middle'
      pen.fillText(text, 18, canvas.height / 2 + 2)
      const map = keep(new THREE.CanvasTexture(canvas))
      map.colorSpace = THREE.SRGBColorSpace
      const sprite = new THREE.Sprite(keep(new THREE.SpriteMaterial({ map, depthTest: false, sizeAttenuation: false })))
      const height = 0.036 * size
      sprite.scale.set((height * canvas.width) / canvas.height, height, 1)
      sprite.center.set(0.5, -0.2)
      sprite.position.copy(position)
      sprite.renderOrder = 10
      scene.add(sprite)
      return sprite
    }

    const materials = { rack: solid('--rack', 0.22), wall: solid('--wall', 0.14), obstacle: solid('--obstacle'), zone: solid('--zone'), target: solid('--target') }
    const racks: THREE.Object3D[] = []
    for (const e of doc.entities) {
      if (!e.geometry || e.geometry.type === 'point') continue
      if (e.kind === 'zone') extrude(outline(e.geometry), -0.02, 0.01, materials.zone)
      const height = measured(e)
      if (e.kind === 'rack' || e.kind === 'obstacle') {
        const body = extrude(outline(e.geometry), 0, height ?? PLACEHOLDER_HEIGHT * unit, height === null ? null : materials[e.kind])
        if (e.kind === 'rack') {
          body.userData.id = e.id
          racks.push(body)
          label(e.code, at(centre(outline(e.geometry)), height ?? PLACEHOLDER_HEIGHT * unit), e.id === targetRack?.id ? '--target' : '--rack-line')
        }
      }
      if (e.geometry.type === 'polyline') {
        const half = Math.max(e.geometry.thickness, 0.02 * unit) / 2
        const line = e.geometry.points
        line.slice(1).forEach((b, i) => {
          const a = line[i]!
          const length = Math.hypot(b[0] - a[0], b[1] - a[1])
          const n: XY = [(-(b[1] - a[1]) / length) * half, ((b[0] - a[0]) / length) * half]
          const wall: XY[] = [[a[0] + n[0], a[1] + n[1]], [b[0] + n[0], b[1] + n[1]], [b[0] - n[0], b[1] - n[1]], [a[0] - n[0], a[1] - n[1]]]
          extrude(wall, 0, height ?? PLACEHOLDER_HEIGHT * unit, height === null ? null : materials.wall)
        })
      }
    }

    // Полки и ячейки: настоящие размеры из карты, поэтому стеллаж не выглядит сплошным блоком.
    const edges: THREE.Vector3[] = []
    const cellLabels: THREE.Sprite[] = []
    for (const e of doc.entities) {
      const cell = e.kind === 'cell' ? cellBox(byId, e.id) : null
      if (!cell) continue
      if (e.id === targetCellId) extrude(cell.points, cell.z, cell.height, materials.target)
      cell.points.forEach((p, i) => {
        const q = cell.points[(i + 1) % 4]!
        edges.push(at(p, cell.z), at(q, cell.z), at(p, cell.z), at(p, cell.z + cell.height))
      })
      if (targetRack && rackOf(byId, e.id)?.id === targetRack.id) {
        const level = byId.get(e.parent_id ?? '')
        const front = centre([cell.points[0]!, cell.points[1]!])
        cellLabels.push(label(`${level?.code ?? ''}/${cell.code}`, at(front, cell.z + cell.height * 0.3), e.id === targetCellId ? '--target' : '--rack-line', 0.7))
      }
    }
    if (edges.length) scene.add(new THREE.LineSegments(keep(new THREE.BufferGeometry().setFromPoints(edges)), thin))

    const tube = (a: XY, b: XY, z: number, radius: number, ...looks: THREE.Material[]) => {
      const geometry = keep(new THREE.TubeGeometry(new THREE.LineCurve3(at(a, z), at(b, z)), 1, radius, 8))
      for (const look of looks) scene.add(new THREE.Mesh(geometry, look))
    }
    // Вторая, бледная копия рисуется поверх тел: линия не пропадает за стеллажом ни при каком повороте.
    const through = (name: string) => flat(name, { depthTest: false, transparent: true, opacity: 0.3 })
    if (alternative && alternative.length > 1) {
      const looks = [flat('--alternative'), through('--alternative')]
      for (const [a, b] of dashes(alternative, 0.28 * unit, 0.2 * unit)) tube(a, b, 0.04 * unit, 0.035 * unit, ...looks)
    }
    const goal = route?.at(-1) ?? null
    if (route && route.length > 1) {
      const looks = [flat('--route'), through('--route')]
      const joint = keep(new THREE.SphereGeometry(0.06 * unit, 12, 8))
      route.slice(1).forEach((b, i) => {
        tube(route[i]!, b, 0.07 * unit, 0.06 * unit, ...looks)
        const ball = new THREE.Mesh(joint, looks[0])
        ball.position.copy(at(b, 0.07 * unit))
        scene.add(ball)
      })
    }
    const here = route?.[0] ?? start
    if (here) {
      const disc = new THREE.Mesh(keep(new THREE.CylinderGeometry(0.2 * unit, 0.2 * unit, 0.1 * unit, 24)), flat('--start'))
      disc.position.copy(at(here, 0.08 * unit))
      scene.add(disc)
      label(startLabel, at(here, 0.2 * unit), '--start')
    }
    if (goal) {
      const cone = new THREE.Mesh(keep(new THREE.ConeGeometry(0.17 * unit, 0.4 * unit, 20)), flat('--target'))
      cone.rotation.x = Math.PI
      cone.position.copy(at(goal, 0.32 * unit))
      scene.add(cone)
      label(goalLabel, at(goal, 0.55 * unit), '--target')
    }

    scene.add(new THREE.HemisphereLight(0xffffff, 0x8899a5, 2.2))
    const sun = new THREE.DirectionalLight(0xffffff, 1.6)
    sun.position.set(-4, 10, 6)
    scene.add(sun)

    const eye = new THREE.PerspectiveCamera(45, 1, 0.02 * span, span * 20)
    const middle = at([(x0 + x1) / 2, (y0 + y1) / 2], 0.5 * unit)
    const controls = new OrbitControls(eye, renderer.domElement)
    controls.maxPolarAngle = Math.PI / 2 - 0.02
    controls.maxDistance = span * 6
    controls.listenToKeyEvents(element)
    const view = (target: THREE.Vector3, direction: THREE.Vector3, length: number) => {
      controls.target.copy(target)
      eye.position.copy(target).add(direction.setLength(length))
      controls.update()
      draw()
    }
    const draw = () => {
      const near = targetRack?.geometry && eye.position.distanceTo(controls.target) < CELL_LABELS_NEAR * unit
      for (const sprite of cellLabels) sprite.visible = Boolean(near)
      renderer.render(scene, eye) // кадр рисуется только при изменении вида
    }
    // Чем уже окно, тем дальше камера: помещение должно быть видно целиком.
    const wide = () => Math.max(1, 1.15 / (element.clientWidth / Math.max(element.clientHeight, 1)))
    const look: Camera = {
      overview: () => view(middle, new THREE.Vector3(-0.25, 0.95, 0.85), span * 1.45 * wide()),
      top: () => view(middle, new THREE.Vector3(0, 1, 0.001), span * 1.4 * wide()),
      target: () => {
        if (targetRack?.geometry?.type !== 'box') return look.overview()
        const g = targetRack.geometry
        const angle = (g.rotation * Math.PI) / 180
        const height = measured(targetRack) ?? PLACEHOLDER_HEIGHT * unit
        // Фронт стеллажа при повороте 0 смотрит в сторону −y этажа, то есть +z сцены.
        view(at([g.x, g.y], height / 2), new THREE.Vector3(Math.sin(angle) + 0.25 * Math.cos(angle), 0.55, Math.cos(angle) - 0.25 * Math.sin(angle)), Math.max(g.width, height, unit) * 1.9 * wide())
      },
    }
    camera.current = look
    if (pose.current?.map === doc.version.id) {
      eye.position.copy(pose.current.position)
      controls.target.copy(pose.current.target)
      controls.update()
    } else look.overview()
    controls.addEventListener('change', draw)

    const canvas = renderer.domElement
    let pressed: XY | null = null
    const press = (e: PointerEvent) => (pressed = [e.clientX, e.clientY])
    const release = (e: PointerEvent) => {
      if (!pressed || Math.hypot(e.clientX - pressed[0], e.clientY - pressed[1]) > 5) return
      const box = canvas.getBoundingClientRect()
      const ray = new THREE.Raycaster()
      ray.setFromCamera(new THREE.Vector2(((e.clientX - box.left) / box.width) * 2 - 1, 1 - ((e.clientY - box.top) / box.height) * 2), eye)
      const hit = ray.intersectObjects(racks, true).find((h) => h.object instanceof THREE.Mesh)
      const id = hit?.object.parent?.userData.id as string | undefined
      if (id) pick.current?.(id)
    }
    const lost = () => setFailed(true)
    canvas.addEventListener('pointerdown', press)
    canvas.addEventListener('pointerup', release)
    canvas.addEventListener('webglcontextlost', lost)
    const resize = new ResizeObserver(() => {
      renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
      renderer.setSize(element.clientWidth, element.clientHeight)
      eye.aspect = element.clientWidth / Math.max(element.clientHeight, 1)
      eye.updateProjectionMatrix()
      draw()
    })
    element.append(canvas)
    resize.observe(element)
    return () => {
      pose.current = { map: doc.version.id, position: eye.position.clone(), target: controls.target.clone() }
      camera.current = null
      canvas.removeEventListener('webglcontextlost', lost)
      resize.disconnect()
      controls.dispose()
      canvas.remove()
      garbage.forEach((g) => g.dispose())
    }
  }, [doc, byId, route, alternative, start, goalLabel, startLabel, targetCellId, targetRack])

  if (failed) {
    return (
      <div className="scene">
        <p className="scene-note" role="alert">Перспектива недоступна: браузер не поддерживает WebGL или отключил его. Маршрут, расстояние и ячейка показаны на плане и в панели слева.</p>
      </div>
    )
  }
  return (
    <div className="scene" ref={host} tabIndex={0} role="application" data-path={JSON.stringify(route ?? [])}
      aria-label="Перспективный вид помещения. Стрелки сдвигают вид, со Shift поворачивают">
      <div className="scene-tools" role="toolbar" aria-label="Камера">
        <button type="button" onClick={() => camera.current?.overview()}>Общий вид</button>
        <button type="button" onClick={() => camera.current?.top()}>Сверху</button>
        <button type="button" disabled={!targetRack?.geometry} onClick={() => camera.current?.target()}>К цели</button>
      </div>
      {(unknown.length > 0 || noCell) && (
        <p className="scene-note">
          {unknown.length > 0 && <>Без измеренных габаритов: {unknown.map((e) => e.name || e.code).join(', ')}. Показаны каркасом условной высоты либо не показаны. </>}
          {noCell && 'Размеры искомой ячейки не измерены, поэтому в объёме она не выделена. '}
        </p>
      )}
    </div>
  )
}
