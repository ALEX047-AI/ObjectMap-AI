import { useCallback, useEffect, useMemo, useReducer, useRef, useState, type FormEvent } from 'react'
import { useApp } from '../app-context'
import { Icon, type IconName } from '../icons'
import { api, ApiError, uuid } from '../lib/api'
import { contentOf, diff, freeCode, history, type Content } from '../lib/draft'
import { metres, when } from '../lib/format'
import { centre, distance, floorToPixel, moved, outline, round, snap } from '../lib/geometry'
import type { Clearance, Entity, Geometry, Issue, MapDocument, MapVersion, Op, PathProposal, QuickPlan, Relation, XY } from '../lib/types'
import { allLayers, LAYERS, MapCanvas, type Layers, type Pointer } from '../map/MapCanvas'
import { Dialog, Empty, ErrorNote, Field, Note, NumberInput } from '../ui'
import { Inspector } from './Inspector'
import { Tree } from './Tree'

type Tool = 'select' | 'zone' | 'wall' | 'obstacle' | 'rack' | 'route_node' | 'access_point' | 'connect' | 'calibrate'
const TOOLS: [Tool, string, string, IconName, string][] = [
  ['select', 'Выбор', 'V', 'cursor', 'Нажмите объект, чтобы выбрать, затем перетащите. Пустое место двигает план.'],
  ['zone', 'Комната', 'Z', 'zone', 'Нажимайте углы комнаты по кругу. Закончить: двойной щелчок или Enter. Отменить: Esc.'],
  ['wall', 'Стена', 'W', 'wall', 'Нажимайте точки стены. Закончить: двойной щелчок или Enter. С Shift линия идёт ровно.'],
  ['obstacle', 'Препятствие', 'O', 'obstacle', 'Нажмите два противоположных угла: стол, колонна, станок.'],
  ['rack', 'Стеллаж', 'R', 'rack', 'Нажмите место, где будет середина стеллажа.'],
  ['route_node', 'Точка пути', 'N', 'node', 'Нажмите место, где человек проходит: вход, поворот, перекрёсток.'],
  ['access_point', 'Подход', 'A', 'access', 'Нажмите место, где человек стоит, когда берёт предмет со стеллажа.'],
  ['connect', 'Проход', 'E', 'path', 'Нажмите две точки по очереди, чтобы соединить их проходом.'],
  ['calibrate', 'Масштаб', '', 'ruler', 'Нажмите на плане две точки, расстояние между которыми измерено.'],
]
const storageKey = (id: string) => `objectmap.draft.${id}`

export function Studio() {
  const { space, floor, map, can, refresh } = useApp()
  const draftId = floor.draft?.id
  const [doc, setDoc] = useState<MapDocument | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [sketching, setSketching] = useState(false)

  const attempt = useCallback(async (work: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await work()
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }, [])
  const loaded = doc?.version.id
  useEffect(() => {
    if (draftId && draftId !== loaded) void attempt(async () => setDoc(await api.get<MapDocument>(`/maps/${draftId}`)))
  }, [draftId, loaded, attempt])

  if (!can.edit) return <Empty title="Нужны права администратора"><p>План меняет администратор помещения. Действующий план открыт в разделе «Найти».</p></Empty>
  if (doc && doc.version.id === draftId) return <Editor key={doc.version.id} initial={doc} sketch={sketching} onClosed={() => (setDoc(null), refresh())} />
  if (draftId) return error ? <ErrorNote error={error} onRetry={() => setDoc(null)} /> : <p className="loading">Загрузка черновика…</p>

  const start = (empty: boolean, sketch = false) =>
    attempt(async () => {
      setSketching(sketch)
      setDoc(await api.post<MapDocument>(`/spaces/${space.id}/maps`, { floor_id: floor.id, empty }))
      refresh()
    })
  return (
    <div className="page">
      <div className="page-head"><h1>План</h1></div>
      <ErrorNote error={error} />
      <Empty title={floor.active ? `Сейчас действует план, версия ${floor.active.number}` : 'Нарисуем план по размерам'}>
        <p>{floor.active ? 'Менять можно спокойно: правки идут в черновик, а поиск работает по прежнему плану, пока вы не опубликуете новый.' : 'Нужны только размеры комнаты и число стеллажей. Остальное программа расставит сама, потом всё можно подвинуть.'}</p>
        {floor.active ? (
          <button type="button" className="primary big" disabled={busy} onClick={() => start(false)}><Icon name="edit" />Изменить план</button>
        ) : (
          <button type="button" className="primary big" disabled={busy} onClick={() => start(true, true)}><Icon name="spark" />Нарисовать по размерам</button>
        )}
        <button type="button" disabled={busy} onClick={() => start(true)}>Начать с чистого листа</button>
      </Empty>
      {map && <div className="preview is-large"><MapCanvas doc={map} label="Действующий план" calm /></div>}
      <Versions />
    </div>
  )
}

function Versions() {
  const { space, floor } = useApp()
  const [items, setItems] = useState<MapVersion[]>([])
  useEffect(() => {
    api.get<{ items: MapVersion[] }>(`/spaces/${space.id}/maps`).then((r) => setItems(r.items.filter((v) => v.floor_id === floor.id)), () => undefined)
  }, [space.id, floor.id])
  if (!items.length) return null
  const state = { draft: 'Черновик', published: 'Действует', archived: 'Архив' }
  return (
    <details className="box">
    <summary>Прежние версии: {items.length}</summary>
    <div className="table-wrap"><table className="table">
      <caption className="visually-hidden">Версии карты этажа</caption>
      <thead><tr><th>Версия</th><th>Состояние</th><th>Действует с</th><th>По</th><th>Автор</th><th>Примечание</th></tr></thead>
      <tbody>{items.map((v) => <tr key={v.id}><td className="num">{v.number}</td><td>{state[v.state]}</td><td>{v.published_at && when(v.published_at)}</td><td>{v.archived_at && when(v.archived_at)}</td><td>{v.created_by}</td><td>{v.note}</td></tr>)}</tbody>
    </table></div>
    </details>
  )
}

function Editor({ initial, sketch, onClosed }: { initial: MapDocument; sketch: boolean; onClosed: () => void }) {
  const { space, notify, refresh, go } = useApp()
  const [version, setVersion] = useState(initial.version)
  const [state, dispatch] = useReducer(history, initial, (d) => {
    const base = contentOf(d)
    const saved = localStorage.getItem(storageKey(d.version.id))
    const pending = saved ? (JSON.parse(saved) as { revision: number; ops: Op[] }) : null
    return history({ base, past: [], now: base, future: [] }, { type: 'reset', content: base, pending: pending?.revision === d.version.revision ? pending.ops : undefined })
  })
  const [tool, setTool] = useState<Tool>('select')
  const [selected, setSelected] = useState<string | null>(null)
  const [points, setPoints] = useState<XY[]>([])
  const [hover, setHover] = useState<XY | null>(null)
  const [from, setFrom] = useState<string | null>(null)
  const [layers, setLayers] = useState<Layers>(allLayers)
  const [snapping, setSnapping] = useState(true)
  const [issues, setIssues] = useState<Issue[] | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [rackAt, setRackAt] = useState<XY | null>(null)
  const [proposal, setProposal] = useState<PathProposal | null>(null)
  const [publishing, setPublishing] = useState(false)
  const [discarding, setDiscarding] = useState(false)
  const [sketching, setSketching] = useState(sketch)
  const drag = useRef<{ id: string; from: XY; geometry: Geometry; handle: number | null; started: boolean } | null>(null)

  const now = state.now
  const pending = useMemo(() => diff(state.base, now), [state.base, now])
  const dirty = pending.length > 0
  const doc = useMemo<MapDocument>(() => ({ version, entities: [...now.entities.values()], relations: [...now.relations.values()], addresses: {} }), [version, now])
  const metric = version.frame.unit === 'm'
  const plan = version.frame.plan
  const selectedEntity = selected ? now.entities.get(selected) : undefined
  const selectedRelation = selected ? now.relations.get(selected) : undefined

  const edit = useCallback((ops: Op[], merge = false) => ops.length > 0 && dispatch({ type: 'edit', ops, merge }), [])
  const put = (entity: Entity, ...rest: Op[]) => (edit([{ op: 'upsert_entity', entity }, ...rest]), setSelected(entity.id))

  // Несохранённые правки переживают закрытие вкладки и потерю связи.
  useEffect(() => {
    const key = storageKey(version.id)
    if (dirty) localStorage.setItem(key, JSON.stringify({ revision: version.revision, ops: pending }))
    else localStorage.removeItem(key)
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty, pending, version.id, version.revision])

  // Диагностику считает сервер по тем же правилам, что и публикация.
  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(() => {
      api.post<{ issues: Issue[] }>(`/maps/${version.id}/validate`, { ops: pending }, controller.signal).then(
        (r) => setIssues(r.issues),
        (e) => !controller.signal.aborted && setIssues([{ code: 'CHECK_FAILED', severity: 'error', message: e.message, entity_ids: [] }]),
      )
    }, 500)
    return () => (clearTimeout(timer), controller.abort())
  }, [pending, version.id, version.revision])

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await work()
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }
  const adopt = (d: MapDocument) => (setVersion(d.version), dispatch({ type: 'reset', content: contentOf(d) }))
  const save = async (): Promise<MapVersion> => {
    if (!dirty) return version
    const saved = await api.patch<MapDocument>(`/maps/${version.id}`, { expected_revision: version.revision, ops: pending })
    setVersion(saved.version)
    dispatch({ type: 'saved', content: contentOf(saved) })
    return saved.version
  }
  const cancel = () => (setPoints([]), setFrom(null), setHover(null))
  const pick = (next: Tool) => (cancel(), setTool(next))

  const finish = () => {
    const clean = points.filter((p, i) => i === 0 || distance(p, points[i - 1]!) > 1e-6)
    cancel()
    if (tool === 'zone' && clean.length >= 3) put(entity('zone', freeCode(now, 'Z', ['zone']), { type: 'polygon', points: clean }, { zone_type: 'room' }))
    if (tool === 'wall' && clean.length >= 2) put(entity('wall', freeCode(now, 'W', ['wall']), { type: 'polyline', points: clean, thickness: metric ? 0.1 : 4 }))
  }

  const actions = { save: () => run(async () => (await save(), notify('Черновик сохранён'))), finish, cancel, remove: () => remove(), pick }
  const shortcuts = useRef(actions)
  useEffect(() => {
    shortcuts.current = actions
  })
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      const field = e.target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)
      if (document.querySelector('dialog[open]')) return
      const command = e.ctrlKey || e.metaKey
      if (command && e.code === 'KeyS') {
        e.preventDefault()
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur() // поле записывает значение при потере фокуса
        setTimeout(() => void shortcuts.current.save())
        return
      }
      if (field) return
      if (command && e.code === 'KeyZ') return e.preventDefault(), dispatch({ type: e.shiftKey ? 'redo' : 'undo' })
      if (command && e.code === 'KeyY') return e.preventDefault(), dispatch({ type: 'redo' })
      if (command || e.altKey) return
      if (e.key === 'Escape') shortcuts.current.cancel()
      if (e.key === 'Enter' && !(e.target instanceof HTMLButtonElement)) shortcuts.current.finish()
      if (e.key === 'Delete' || e.key === 'Backspace') shortcuts.current.remove()
      // e.code не зависит от раскладки: клавиши работают и в русской.
      const next = TOOLS.find(([, , key]) => key && e.code === `Key${key}`)
      if (next) shortcuts.current.pick(next[0])
    }
    window.addEventListener('keydown', press)
    return () => window.removeEventListener('keydown', press)
  }, [])

  const remove = () => {
    if (!selected) return
    edit([{ op: now.entities.has(selected) ? 'delete_entity' : 'delete_relation', id: selected }])
    setSelected(null)
  }

  const step = snapping ? (metric ? 0.1 : 5) : 0
  const place = (p: Pointer): XY => {
    const at = snap(p.world, step)
    const last = points.at(-1)
    if (!p.shift || !last) return [round(at[0]), round(at[1])]
    return Math.abs(at[0] - last[0]) > Math.abs(at[1] - last[1]) ? [at[0], last[1]] : [last[0], at[1]]
  }

  const down = (p: Pointer): boolean => {
    if (tool !== 'select' || !p.target) return false
    const e = now.entities.get(p.target)
    if (p.target !== selected || !e?.geometry) return false
    drag.current = { id: e.id, from: p.world, geometry: e.geometry, handle: p.handle, started: false }
    return true
  }
  const move = (p: Pointer) => {
    const d = drag.current
    if (!d) return tool === 'select' ? undefined : setHover(tool === 'calibrate' ? p.world : place(p))
    const e = now.entities.get(d.id)
    if (!e) return
    let next: Geometry
    if (d.handle !== null && (d.geometry.type === 'polygon' || d.geometry.type === 'polyline')) {
      const target = snap(p.world, step)
      next = { ...d.geometry, points: d.geometry.points.map((q, i) => (i === d.handle ? target : q)) }
    } else {
      const anchor = d.geometry.type === 'point' || d.geometry.type === 'box' ? ([d.geometry.x, d.geometry.y] as XY) : d.geometry.points[0]!
      const target = snap([anchor[0] + p.world[0] - d.from[0], anchor[1] + p.world[1] - d.from[1]], step)
      next = moved(d.geometry, target[0] - anchor[0], target[1] - anchor[1])
    }
    edit([{ op: 'upsert_entity', entity: { ...e, geometry: next } }], d.started)
    d.started = true
  }

  const click = (p: Pointer) => {
    drag.current = null
    const at = place(p)
    const hit = now.entities.get(p.target ?? '')
    switch (tool) {
      case 'select':
        return setSelected(p.target)
      case 'route_node':
      case 'access_point':
        return put(entity(tool, freeCode(now, tool === 'route_node' ? 'N' : 'A', ['route_node', 'access_point']), { type: 'point', x: at[0], y: at[1] }))
      case 'rack':
        return setRackAt(at)
      case 'obstacle': {
        const a = points[0]
        if (!a) return setPoints([at])
        cancel()
        const [width, depth] = [Math.abs(at[0] - a[0]), Math.abs(at[1] - a[1])]
        if (width > 0 && depth > 0) put(entity('obstacle', freeCode(now, 'O', ['obstacle']), { type: 'box', ...xy(centre([a, at])), width: round(width), depth: round(depth), rotation: 0 }))
        return
      }
      case 'connect': {
        if (hit?.kind !== 'route_node' && hit?.kind !== 'access_point') return notify('Проход соединяет точки пути и подходы')
        if (!from || from === hit.id) return setFrom(from ? null : hit.id)
        const exists = doc.relations.find((r) => r.type === 'CONNECTED_TO' && [r.source_id, r.target_id].sort().join() === [from, hit.id].sort().join())
        const relation: Relation = exists ?? { id: uuid(), type: 'CONNECTED_TO', source_id: from, target_id: hit.id, props: {} }
        if (!exists) edit([{ op: 'upsert_relation', relation }])
        setSelected(relation.id)
        return setFrom(hit.id)
      }
      case 'calibrate':
        return setPoints(points.length >= 2 ? [p.world] : [...points, p.world])
      default:
        // Второй щелчок двойного нажатия попадает в ту же точку и вершину не добавляет.
        if (!points.length || distance(points.at(-1)!, at) > 1e-6) setPoints([...points, at])
    }
  }

  const attachPlan = (file: File | undefined) =>
    file &&
    run(async () => {
      const saved = await save()
      const media = await api.upload<{ id: string }>(`/spaces/${space.id}/media`, file)
      adopt(await api.post<MapDocument>(`/maps/${version.id}/plan`, { expected_revision: saved.revision, media_id: media.id }))
      pick('calibrate')
      notify('План загружен. Укажите масштаб по двум точкам')
    })
  const calibrate = (length: number) =>
    run(async () => {
      if (!plan) return
      const [p1, p2] = points.map((p) => floorToPixel(plan, p))
      const saved = await save()
      adopt(await api.post<MapDocument>(`/maps/${version.id}/calibrate`, { expected_revision: saved.revision, p1, p2, length_m: length }))
      pick('select')
      notify('Масштаб установлен')
    })
  const setClearance = (profiles: Record<string, Clearance>) =>
    run(async () => {
      const saved = await save()
      adopt(await api.put<MapDocument>(`/maps/${version.id}/passability`, { expected_revision: saved.revision, profiles }))
      notify('Габариты движения записаны')
    })
  const propose = () =>
    run(async () => {
      const access_profile = Object.keys(version.frame.passability)[0] ?? 'walking'
      setProposal(await api.post<PathProposal>(`/maps/${version.id}/propose-paths`, { ops: pending, access_profile }))
    })
  const publish = (note: string) =>
    run(async () => {
      const saved = await save()
      await api.post(`/maps/${version.id}/publish`, { expected_revision: saved.revision, note })
      localStorage.removeItem(storageKey(version.id))
      notify('План опубликован, можно искать предметы')
      refresh()
      go('navigator')
    }).finally(() => setPublishing(false))
  const discard = () =>
    run(async () => {
      await api.delete(`/maps/${version.id}`)
      localStorage.removeItem(storageKey(version.id))
      onClosed()
    })

  const errors = useMemo(() => issues?.filter((i) => i.severity !== 'warning') ?? [], [issues])
  const marked = useMemo(() => new Set([...errors.flatMap((i) => i.entity_ids), ...(from ? [from] : [])]), [errors, from])
  const conflict = error instanceof ApiError && error.code === 'REVISION_CONFLICT'
  const hint = TOOLS.find(([id]) => id === tool)![4]
  const shape = selectedEntity?.geometry
  const handles = tool === 'select' && (shape?.type === 'polygon' || shape?.type === 'polyline') ? shape.points : undefined

  return (
    <div className="workspace is-studio">
      <aside className="panel narrow" aria-label="Структура карты">
        <Stages content={now} issues={issues} metric={metric} busy={busy} onSketch={() => setSketching(true)} onTool={pick} onPaths={propose} onPublish={() => setPublishing(true)} />
        <details className="more">
          <summary>Все объекты</summary>
          <Tree content={now} selected={selected} onSelect={setSelected} />
        </details>
        <details className="more">
          <summary>Слои и сетка</summary>
          {LAYERS.map(([id, title]) => (
            <label key={id} className="check"><input type="checkbox" checked={layers[id]} onChange={(e) => setLayers({ ...layers, [id]: e.target.checked })} /> {title}</label>
          ))}
          <label className="check"><input type="checkbox" checked={snapping} onChange={(e) => setSnapping(e.target.checked)} /> Ровнять по шагу {metric ? '0,1 м' : '5 пкс'}</label>
        </details>
      </aside>

      <section className="stage">
        <div className="stage-bar">
          <strong>Черновик, версия {version.number}</strong>
          <span className={`state ${dirty ? 'warn' : 'muted'}`} data-testid="dirty">{dirty ? `Не сохранено изменений: ${pending.length}` : 'Сохранено'}</span>
          <button type="button" className="icon-only quiet" title="Отменить, Ctrl+Z" aria-label="Отменить" onClick={() => dispatch({ type: 'undo' })} disabled={!state.past.length}><Icon name="undo" /></button>
          <button type="button" className="icon-only quiet" title="Повторить, Ctrl+Y" aria-label="Повторить" onClick={() => dispatch({ type: 'redo' })} disabled={!state.future.length}><Icon name="redo" /></button>
          <button type="button" onClick={actions.save} disabled={busy}>Сохранить</button>
          <button type="button" className="primary" onClick={() => setPublishing(true)} disabled={busy || !issues || errors.length > 0}>Опубликовать</button>
        </div>
        <div className="toolbar" role="toolbar" aria-label="Инструменты">
          {TOOLS.filter(([id]) => id !== 'calibrate' || plan).map(([id, title, key, icon]) => (
            <button key={id} type="button" aria-pressed={tool === id} onClick={() => pick(id)} title={key ? `Клавиша ${key}` : undefined}><Icon name={icon} size={24} />{title}</button>
          ))}
          <span className="divider" />
          <button type="button" disabled={busy} onClick={propose} title="Построить проходы по стенам, стеллажам и габаритам движения"><Icon name="spark" size={24} />Предложить проходы</button>
          <label className="button">
            <Icon name="file" size={24} />{plan ? 'Заменить чертёж' : 'Чертёж или скан'}
            <input type="file" accept="image/png,image/jpeg" className="visually-hidden" onChange={(e) => (void attachPlan(e.target.files?.[0]), (e.target.value = ''))} />
          </label>
        </div>
        <p className="hint row"><span>{hint}</span>{!metric && <span>Масштаб не задан, размеры в пикселях</span>}</p>
        {conflict ? (
          <div className="note is-error" role="alert">
            <p>Черновик изменили в другом окне. Ваши правки остались на экране, но сохранить их поверх чужих нельзя.</p>
            <button type="button" onClick={() => run(async () => adopt(await api.get<MapDocument>(`/maps/${version.id}`)))}>Отказаться от своих правок и загрузить свежую версию</button>
          </div>
        ) : <ErrorNote error={error} />}
        <MapCanvas
          doc={doc}
          layers={layers}
          label="Редактор карты"
          selected={selected}
          highlighted={marked}
          crosshair={tool !== 'select'}
          handles={handles}
          onDown={(p) => (p.handle !== null && selectedEntity?.geometry ? ((drag.current = { id: selectedEntity.id, from: p.world, geometry: selectedEntity.geometry, handle: p.handle, started: false }), true) : down(p))}
          onMove={move}
          onUp={() => (drag.current = null)}
          onClick={click}
          onDoubleClick={finish}
          overlay={(project, view) => <>{tool === 'select' && metric && shape && <Dimensions geometry={shape} project={project} scale={view.scale} />}<Sketch tool={tool} points={points} hover={hover} from={from ? now.entities.get(from) : undefined} project={project} metric={metric} /></>}
        />
      </section>

      <aside className="panel side" aria-label="Свойства и проверка">
        {tool === 'calibrate' && points.length === 2 && <CalibrationForm busy={busy} onSubmit={calibrate} />}
        <Inspector key={selected ?? 'none'} content={now} entity={selectedEntity} relation={selectedRelation} metric={metric} onEdit={edit} onSelect={setSelected} onRemove={remove} profiles={profileTitles(version.frame.passability)} />
        <section aria-label="Проверка карты">
          <h3>Проверка</h3>
          {!issues && <p className="muted">Проверяется…</p>}
          {issues?.length === 0 && <Note kind="ok">Ошибок нет, план можно публиковать.</Note>}
          <ul className="issues">
            {issues?.slice(0, 40).map((i, n) => (
              <li key={n} className={i.severity === 'warning' ? '' : 'is-error'}>
                <button type="button" onClick={() => setSelected(i.entity_ids[0] ?? null)} disabled={!i.entity_ids.length}>
                  <b>{i.severity === 'warning' ? 'Внимание' : 'Ошибка'}</b> {i.message}
                </button>
              </li>
            ))}
          </ul>
        </section>
        {!selected && metric && (
          <details className="more">
            <summary>Кто здесь ходит</summary>
            <PassabilityForm key={version.revision} value={version.frame.passability} busy={busy} onSubmit={setClearance} />
          </details>
        )}
        <button type="button" className="quiet danger" onClick={() => setDiscarding(true)}>Удалить черновик</button>
      </aside>

      {rackAt && <RackDialog at={rackAt} code={freeCode(now, 'R', ['rack'])} content={now} metric={metric} onClose={() => setRackAt(null)}
        onAdd={(ops, id) => (edit(ops), setSelected(id), setRackAt(null), pick('select'))} />}
      {sketching && (
        <RoomWizard version={version} filled={now.entities.size > 0} onClose={() => setSketching(false)}
          onApply={(room) => run(async () => {
            const saved = await save()
            adopt(await api.post<MapDocument>(`/maps/${version.id}/quick-plan`, { expected_revision: saved.revision, ...room }))
            setSketching(false)
            notify('План готов. Подвиньте, что нужно, и опубликуйте')
          })} />
      )}
      {proposal && (
        <Dialog title="Предложенные проходы" onClose={() => setProposal(null)}>
          {proposal.ops.length ? (
            <p>Проходов: {proposal.stats.passages}, общей длиной {metres(proposal.stats.length_m)}. Новых точек пути: {proposal.stats.nodes}, подходов: {proposal.stats.access_points}. Соединено мест: {proposal.stats.reached} из {proposal.stats.targets}.</p>
          ) : <p>Добавлять нечего: нужные места уже соединены.</p>}
          {proposal.warnings.length > 0 && <Note kind="warning"><ul>{proposal.warnings.map((w, i) => <li key={i}>{w.message}</li>)}</ul></Note>}
          <p className="muted">Это черновая сеть по внесённым размерам для профиля «{profileTitles(version.frame.passability)[0]![1]}». Проверьте её на месте. Добавление отменяется одной кнопкой «Отменить».</p>
          <footer>
            <button type="button" onClick={() => setProposal(null)}>Не добавлять</button>
            <button type="button" className="primary" disabled={!proposal.ops.length} onClick={() => (edit(proposal.ops), setProposal(null), notify('Проходы добавлены в черновик'))}>Добавить в черновик</button>
          </footer>
        </Dialog>
      )}
      {publishing && (
        <Dialog title="Опубликовать план" onClose={() => setPublishing(false)}>
          <form onSubmit={(e) => (e.preventDefault(), void publish(String(new FormData(e.currentTarget).get('note') ?? '')))}>
            <p>Поиск и маршруты сразу перейдут на этот план. Прежняя версия останется в архиве.</p>
            {issues && issues.length > 0 && <Note kind="warning">Есть предупреждения: {issues.length}. Публикации они не мешают.</Note>}
            <Field label="Что изменилось" hint="Необязательно"><input name="note" maxLength={500} autoFocus /></Field>
            <footer><button className="primary" disabled={busy}>Опубликовать</button></footer>
          </form>
        </Dialog>
      )}
      {discarding && (
        <Dialog title="Удалить черновик?" onClose={() => setDiscarding(false)}>
          <p>Все правки версии {version.number} пропадут без возможности восстановления. Действующий план не изменится.</p>
          <footer><button type="button" onClick={() => setDiscarding(false)}>Оставить</button><button type="button" className="danger" disabled={busy} onClick={discard}>Удалить черновик</button></footer>
        </Dialog>
      )}
    </div>
  )
}

interface StagesProps {
  content: Content
  issues: Issue[] | null
  metric: boolean
  busy: boolean
  onSketch: () => void
  onTool: (tool: Tool) => void
  onPaths: () => void
  onPublish: () => void
}

/** Порядок работы над планом: что уже готово и что делать дальше. */
function Stages({ content, issues, metric, busy, onSketch, onTool, onPaths, onPublish }: StagesProps) {
  const all = [...content.entities.values()]
  const count = (kind: Entity['kind']) => all.filter((e) => e.kind === kind).length
  const [rooms, racks, access] = [count('zone') + count('wall'), count('rack'), count('access_point')]
  const errors = issues?.filter((i) => i.severity !== 'warning').length ?? 0
  const entry = all.some((e) => (e.kind === 'route_node' || e.kind === 'access_point') && /вход|дверь/i.test(e.name))
  const links = [...content.relations.values()].filter((r) => r.type === 'CONNECTED_TO').length
  const steps: [string, string, boolean, () => void][] = [
    ['Комната', rooms ? 'нарисована' : 'обведите углы', rooms > 0, () => onTool('zone')],
    ['Стеллажи', racks ? `поставлено: ${racks}` : 'поставьте на план', racks > 0, () => onTool('rack')],
    ['Вход', entry ? 'отмечен' : 'поставьте точку и назовите «Вход»', entry, () => onTool('route_node')],
    ['Проходы', links ? `проложено: ${links}` : 'программа предложит сама', links > 0 && access > 0, onPaths],
    ['Публикация', !issues ? 'проверяется…' : errors ? `сначала исправьте ошибки: ${errors}` : 'ошибок нет', false, onPublish],
  ]
  const next = steps.findIndex(([, , done]) => !done)
  return (
    <section aria-label="Шаги">
      {metric && all.length === 0 && <button type="button" className="primary big" disabled={busy} onClick={onSketch}><Icon name="spark" />Нарисовать по размерам</button>}
      <ol className="stages">
        {steps.map(([title, note, done, act], i) => (
          <li key={title} className={done ? 'is-done' : i === next ? 'is-next' : ''}>
            <button type="button" disabled={busy || (act === onPublish && (!issues || errors > 0))} onClick={act}>
              <span className="dot">{done ? <Icon name="check" size={18} /> : i + 1}</span>
              <span>{title}<br /><small>{note}</small></span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  )
}

type RoomSketch = Record<'width' | 'depth' | 'racks' | 'levels' | 'cells', number>
const SLIDERS: [keyof RoomSketch, string, number, number, number][] = [
  ['width', 'Ширина комнаты, м', 2, 30, 0.1],
  ['depth', 'Глубина комнаты, м', 2, 30, 0.1],
  ['racks', 'Стеллажей', 1, 40, 1],
  ['levels', 'Полок в стеллаже', 1, 8, 1],
  ['cells', 'Мест на полке', 1, 10, 1],
]

function RoomWizard({ version, filled, onClose, onApply }: { version: MapVersion; filled: boolean; onClose: () => void; onApply: (room: RoomSketch) => Promise<void> }) {
  const [room, setRoom] = useState<RoomSketch>({ width: 8, depth: 6, racks: 4, levels: 4, cells: 4 })
  const [plan, setPlan] = useState<QuickPlan | null>(null)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(() => {
      api.post<QuickPlan>('/tools/quick-plan', room, controller.signal).then(
        (p) => (setPlan(p), setError(null)),
        (e) => !controller.signal.aborted && (setPlan(null), setError(e)),
      )
    }, 150)
    return () => (clearTimeout(timer), controller.abort())
  }, [room])
  const doc = useMemo<MapDocument | null>(() => plan && { version, entities: plan.entities, relations: plan.relations, addresses: {} }, [version, plan])
  return (
    <Dialog title="План по размерам" wide onClose={onClose}>
      <form onSubmit={(e) => (e.preventDefault(), void onApply(room))}>
        <div className="grid-2">
          <div className="stack">
            {SLIDERS.map(([key, title, min, max, step]) => (
              <div key={key} className="sizer">
                <label htmlFor={`room-${key}`}>{title}</label>
                <input id={`room-${key}`} type="range" min={min} max={max} step={step} value={room[key]} onChange={(e) => setRoom({ ...room, [key]: Number(e.target.value) })} />
                <NumberInput label={`${title}, число`} value={room[key]} onCommit={(v) => v !== null && v > 0 && setRoom({ ...room, [key]: v })} />
              </div>
            ))}
          </div>
          <div>
            <div className="preview">{doc && <MapCanvas key={`${room.width}x${room.depth}`} doc={doc} label="Предпросмотр плана" calm />}</div>
            {plan && <p className="muted">В такую комнату поместится до {plan.capacity} стеллажей 2 × 0,6 м с проходами 1,2 м.</p>}
            <ErrorNote error={error} />
          </div>
        </div>
        {filled && <Note kind="warning">Всё, что сейчас есть в черновике, заменится этим планом.</Note>}
        <p className="muted">Это заготовка по введённым числам. Сверьте её с комнатой: расстояния верны настолько, насколько верны размеры.</p>
        <footer><button type="button" onClick={onClose}>Рисовать вручную</button><button className="primary" disabled={!plan}>Готово</button></footer>
      </form>
    </Dialog>
  )
}

const xy = ([x, y]: XY) => ({ x: round(x), y: round(y) })
const entity = (kind: Entity['kind'], code: string, geometry: Geometry, props: Record<string, unknown> = {}): Entity => ({ id: uuid(), kind, code, name: '', parent_id: null, geometry, props })

function Sketch({ tool, points, hover, from, project, metric }: { tool: Tool; points: XY[]; hover: XY | null; from?: Entity; project: (p: XY) => XY; metric: boolean }) {
  const start = from?.geometry?.type === 'point' ? ([[from.geometry.x, from.geometry.y]] as XY[]) : points
  let line = tool === 'calibrate' && points.length === 2 ? points : hover ? [...start, hover] : start
  if (tool === 'obstacle' && points[0] && hover) line = [points[0], [hover[0], points[0][1]], hover, [points[0][0], hover[1]], points[0]]
  const [a, b] = [line.at(-2), line.at(-1)]
  const label = a && b && metric && tool !== 'calibrate' && tool !== 'obstacle' ? metres(distance(a, b)) : null
  return (
    <g className="sketch">
      {line.length > 1 && <polyline points={line.map((p) => project(p).join(',')).join(' ')} />}
      {line.map((p, i) => {
        const [x, y] = project(p)
        return <circle key={i} cx={x} cy={y} r={4} />
      })}
      {label && <text x={project(b!)[0] + 12} y={project(b!)[1] - 12}>{label}</text>}
    </g>
  )
}

/** Размеры сторон выбранного объекта прямо на чертеже. */
function Dimensions({ geometry, project, scale }: { geometry: Geometry; project: (p: XY) => XY; scale: number }) {
  if (geometry.type === 'point') return null
  const points = outline(geometry)
  const sides = points.slice(1).map((p, i) => [points[i]!, p] as const)
  if (geometry.type === 'polygon') sides.push([points.at(-1)!, points[0]!])
  if (geometry.type === 'box') sides.splice(2)
  return (
    <g className="dimensions">
      {sides.filter(([a, b]) => distance(a, b) * scale > 30).map(([a, b], i) => {
        const [x, y] = project(centre([a, b]))
        return <text key={i} x={x} y={y - 6}>{metres(distance(a, b))}</text>
      })}
    </g>
  )
}

const profileTitles = (profiles: Record<string, Clearance>): [string, string][] =>
  Object.keys(profiles).length ? Object.entries(profiles).map(([id, p]) => [id, p.title || id]) : [['walking', 'Пешком']]

const PROFILES = [['walking', 'Пешком'], ['cart', 'С тележкой']] as const

/** Габариты того, кто идёт по карте. Без них сервер проверяет только осевую линию и предупреждает об этом. */
function PassabilityForm({ value, busy, onSubmit }: { value: Record<string, Clearance>; busy: boolean; onSubmit: (v: Record<string, Clearance>) => void }) {
  const [rows, setRows] = useState(() => PROFILES.map(([id, title]) => {
    const p = value[id]
    return { id, title: p?.title || title, width: p ? round(p.radius_m * 2) : null, margin: p ? p.margin_m : null, measured: p?.basis === 'measured' }
  }))
  const change = (id: string, patch: object) => setRows(rows.map((r) => (r.id === id ? { ...r, ...patch } : r)))
  const rest = Object.fromEntries(Object.entries(value).filter(([id]) => !PROFILES.some(([known]) => known === id)))
  const submit = () => {
    const filled = rows.filter((r) => r.width !== null && r.width > 0)
    onSubmit({ ...rest, ...Object.fromEntries(filled.map((r) => [r.id, { title: r.title, radius_m: r.width! / 2, margin_m: r.margin ?? 0, basis: r.measured ? 'measured' : 'assumed' }])) })
  }
  return (
    <section aria-label="Габариты движения">
      <h3>Габариты движения</h3>
      <p className="muted">Маршрут пройдёт только там, где хватает ширины с запасом по обе стороны. Измерьте человека с грузом или тележку. Пустая ширина снимает проверку.</p>
      {rows.map((r) => (
        <fieldset key={r.id} aria-label={r.title}>
          <h4>{r.title}</h4>
          <div className="grid-2">
            <Field label="Ширина, м"><NumberInput label={`${r.title}: ширина, м`} value={r.width} onCommit={(width) => change(r.id, { width })} /></Field>
            <Field label="Запас с боков, м"><NumberInput label={`${r.title}: запас, м`} value={r.margin} onCommit={(margin) => change(r.id, { margin })} /></Field>
          </div>
          <label className="check"><input type="checkbox" checked={r.measured} onChange={(e) => change(r.id, { measured: e.target.checked })} /> Измерено на площадке</label>
        </fieldset>
      ))}
      <button type="button" disabled={busy} onClick={submit}>Записать габариты</button>
    </section>
  )
}

function CalibrationForm({ busy, onSubmit }: { busy: boolean; onSubmit: (length: number) => void }) {
  const [value, setValue] = useState('')
  const length = Number(value.replace(',', '.'))
  return (
    <form className="calibration" onSubmit={(e) => (e.preventDefault(), onSubmit(length))}>
      <h3>Масштаб плана</h3>
      <Field label="Расстояние между точками, м"><input value={value} onChange={(e) => setValue(e.target.value)} inputMode="decimal" autoFocus /></Field>
      <button className="primary" disabled={busy || !(length > 0)}>Установить масштаб</button>
    </form>
  )
}

function RackDialog({ at, code, content, metric, onClose, onAdd }: { at: XY; code: string; content: Content; metric: boolean; onClose: () => void; onAdd: (ops: Op[], id: string) => void }) {
  const { profile } = useApp()
  const [error, setError] = useState<unknown>(null)
  const access = [...content.entities.values()].filter((e) => e.kind === 'access_point')
  const near = access.map((e) => [distance(at, centre(outline(e.geometry!))), e] as const).sort((a, b) => a[0] - b[0])[0]?.[1]
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const n = (key: string) => Number(String(form.get(key)).replace(',', '.'))
    try {
      const body = {
        code: form.get('code'), name: form.get('name'), x: at[0], y: at[1], width: n('width'), depth: n('depth'), rotation: n('rotation'),
        height: form.get('height') ? n('height') : null, sections: n('sections'), levels: n('levels'), cells: n('cells'),
      }
      const { entities } = await api.post<{ entities: Entity[] }>('/tools/rack-template', body)
      const ops: Op[] = entities.map((e) => ({ op: 'upsert_entity', entity: e }))
      const target = String(form.get('access'))
      if (target) ops.push({ op: 'upsert_relation', relation: { id: uuid(), type: 'ACCESS_VIA', source_id: entities[0]!.id, target_id: target, props: {} } })
      onAdd(ops, entities[0]!.id)
    } catch (e) {
      setError(e)
    }
  }
  const unit = metric ? 'м' : 'пкс'
  return (
    <Dialog title={`${profile.terms.rack}: новый`} onClose={onClose}>
      <form onSubmit={submit}>
        <div className="grid-2">
          <Field label="Код" hint="Первая часть адреса"><input name="code" defaultValue={code} required maxLength={60} autoFocus /></Field>
          <Field label="Название"><input name="name" maxLength={200} /></Field>
          <Field label={`Ширина по фронту, ${unit}`}><input name="width" defaultValue={metric ? '2' : '80'} required inputMode="decimal" /></Field>
          <Field label={`Глубина, ${unit}`}><input name="depth" defaultValue={metric ? '0,6' : '25'} required inputMode="decimal" /></Field>
          <Field label="Высота, м" hint="Пусто, если не измерена"><input name="height" inputMode="decimal" /></Field>
          <Field label="Фронт обращён">
            <select name="rotation" defaultValue="0"><option value="0">вниз</option><option value="90">вправо</option><option value="180">вверх</option><option value="270">влево</option></select>
          </Field>
          <Field label="Секций"><input name="sections" type="number" min={1} max={20} defaultValue={1} required /></Field>
          <Field label="Уровней"><input name="levels" type="number" min={1} max={20} defaultValue={3} required /></Field>
          <Field label="Ячеек на уровне"><input name="cells" type="number" min={1} max={30} defaultValue={4} required /></Field>
          <Field label="Подход">
            <select name="access" defaultValue={near?.id ?? ''}><option value="">Назначить позже</option>{access.map((e) => <option key={e.id} value={e.id}>{e.name || e.code}</option>)}</select>
          </Field>
        </div>
        <ErrorNote error={error} />
        <footer><button className="primary">Добавить на карту</button></footer>
      </form>
    </Dialog>
  )
}

