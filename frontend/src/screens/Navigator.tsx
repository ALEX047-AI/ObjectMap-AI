import { lazy, Suspense, useEffect, useState } from 'react'
import { useApp } from '../app-context'
import { Icon, type IconName } from '../icons'
import { api, ApiError, useLoad } from '../lib/api'
import { metres, plural, POSITION, SOURCE, spoken, spokenLine, WARNING, when } from '../lib/format'
import type { Answer, Block, Found, Product, RackCell, Route, Step, Tour, XY } from '../lib/types'
import { MapCanvas, type Pointer } from '../map/MapCanvas'
import { Empty, ErrorNote, Field, Note, Segmented } from '../ui'
import { LabelDialog } from './LabelScan'
import { ObservationForm } from './ObservationForm'
import { PhotoFind } from './PhotoFind'
import { Picking } from './Picking'
import { Corrected, ItemRow, placeText, useDebounced } from './ProductSearch'
import { RackView } from './RackView'
import { Tile } from './Thumb'

const Scene3D = lazy(() => import('../map/Scene3D'))
const MAX_LIST = 30

export type Start = { floor: string } & ({ node: string } | { point: XY })

/** Старт в адресе страницы: «этаж~узел» или «этаж~x,y». */
function readStart(text: string | null): Start | null {
  const [floor, place] = (text ?? '').split('~')
  if (!floor || !place) return null
  const [x, y] = place.split(',').map(Number)
  return Number.isFinite(x) && Number.isFinite(y) ? { floor, point: [x!, y!] } : { floor, node: place }
}
const writeStart = (s: Start) => `${s.floor}~${'node' in s ? s.node : s.point.map((v) => v.toFixed(3)).join(',')}`
export const startBody = (s: Start) => ('node' in s ? { start_node_id: s.node } : { start_point: s.point })

export function Navigator() {
  const { space, floor, map, profile, go, showFloor, can, params, refresh, notify } = useApp()
  // Экран открывается заново при смене этажа и версии карты, поэтому выбор хранится в адресе страницы.
  const [saved] = useState(() => new URLSearchParams(location.hash.split('?')[1]))
  const [query, setQuery] = useState(saved.get('q') ?? '')
  const [productId, setProductId] = useState<string | null>(saved.get('product'))
  const [placementId, setPlacementId] = useState<string | null>(saved.get('place'))
  /** Список сбора: null — обычный поиск, иначе выбранные предметы. */
  const [list, setList] = useState<string[] | null>(() => (saved.has('list') ? saved.get('list')!.split(',').filter(Boolean) : null))
  const [collecting, setCollecting] = useState(saved.get('go') === '1')
  const nodes = (map?.entities ?? []).filter((e) => e.kind === 'route_node' || e.kind === 'access_point')
  const [chosen, setStart] = useState<Start | null>(() => {
    const known = readStart(saved.get('from'))
    if (known && space.floors.some((f) => f.id === known.floor)) return known
    const entry = nodes.find((n) => /вход|дверь|entrance/i.test(`${n.name} ${n.code}`))
    return entry ? { floor: floor.id, node: entry.id } : null
  })
  // Точка пути могла исчезнуть с новой версией карты.
  const start = chosen?.floor === floor.id && 'node' in chosen && !nodes.some((n) => n.id === chosen.node) ? null : chosen
  const [profileId, setProfileId] = useState(saved.get('walk') ?? 'walking')
  const profiles = Object.entries(map?.version.frame.passability ?? {}).sort(([a], [b]) => Number(b === 'walking') - Number(a === 'walking'))
  const walker = profiles.some(([id]) => id === profileId) ? profileId : 'walking'
  const [picking, setPicking] = useState(false)
  const [mode, setMode] = useState<'2d' | '3d'>('2d')
  const [selected, setSelected] = useState<string | null>(null)
  const [cell, setCell] = useState<RackCell | null>(null)
  const [printing, setPrinting] = useState<RackCell | null>(null)
  const [observing, setObserving] = useState(false)
  const [photo, setPhoto] = useState(false)
  const [tick, setTick] = useState(0)
  const [detailed, setDetailed] = useState(false)
  const [stop, setStop] = useState(0)

  // Маршрут строится от карты того этажа, где стоит человек, а открыт может быть любой этаж.
  const mapId = (start ? space.floors.find((f) => f.id === start.floor)?.active?.id : map?.version.id) ?? null
  const from = start ? writeStart(start) : ''
  useEffect(() => {
    const [path, text] = location.hash.split('?')
    if ((path!.split('/')[2] || 'navigator') !== 'navigator') return // адрес уже сменился на другой раздел, чужие параметры не трогать
    const next = new URLSearchParams(text)
    const kept = { q: query, product: productId, place: placementId, from, walk: profileId === 'walking' ? '' : profileId, list: list?.length ? list.join() : '', go: collecting ? '1' : '' }
    for (const [key, value] of Object.entries(kept)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    if (list && !list.length) next.set('list', '')
    history.replaceState(history.state, '', `${path}?${next}`)
  }, [query, productId, placementId, from, profileId, list, collecting, params])

  const q = useDebounced(query.trim())
  const all = useLoad(async (s) => (q ? null : api.get<Found>('/search', { space_id: space.id, limit: 60 }, s)), [space.id, q === '', space.event_seq])
  const answer = useLoad(async (s) => (q ? api.get<Answer>(`/spaces/${space.id}/ask`, { q }, s) : null), [space.id, q, space.event_seq])
  const product = useLoad(async (s) => (productId ? api.get<Product>(`/products/${productId}`, {}, s) : null), [productId, tick])
  const blocks = useLoad((s) => api.get<{ items: Block[] }>(`/spaces/${space.id}/blocks`, {}, s), [space.id, tick])
  const wanted = mapId && productId && start && !collecting ? { mapId, productId, placementId, start, walker } : null
  const route = useLoad(
    async (s) =>
      wanted &&
      api.post<Route>('/routes/plan', {
        map_version_id: wanted.mapId, ...startBody(wanted.start), access_profile: wanted.walker,
        ...(wanted.placementId ? { target_placement_id: wanted.placementId } : { product_id: wanted.productId }),
      }, s),
    [wanted, tick],
  )
  const errand = collecting && mapId && start && list?.length ? { mapId, start, walker, list } : null
  const tour = useLoad(
    async (s) => errand && api.post<Tour>('/routes/tour', { map_version_id: errand.mapId, ...startBody(errand.start), access_profile: errand.walker, product_ids: errand.list }, s),
    [errand, tick],
  )
  const failure = collecting ? tour.error : route.error
  const stale = failure instanceof ApiError && failure.code === 'MAP_STALE'
  useEffect(() => {
    if (stale) refresh() // карту обновили в другом окне: берём действующую версию и строим маршрут заново
  }, [stale, refresh])

  if (!map) {
    return (
      <div className="workspace">
        <Empty title="Сначала нужен план помещения">
          <p>Укажите размеры комнаты и число стеллажей, и программа сама нарисует черновик. Это займёт около минуты.</p>
          {can.edit ? <button type="button" className="primary big" onClick={() => go('studio')}><Icon name="plan" />Создать план</button> : <p className="muted">План создаёт администратор помещения.</p>}
        </Empty>
      </div>
    )
  }

  const terms = profile.terms
  const path = wanted && !route.error && !route.loading && route.data?.map_version_id === mapId ? route.data : null
  const trip = errand && !tour.error && !tour.loading && tour.data?.map_version_id === mapId ? tour.data : null
  const now = trip?.stops[Math.min(stop, trip.stops.length - 1)] ?? null
  const shownLegs = path?.legs ?? (stop < (trip?.stops.length ?? 0) ? (now?.legs ?? []) : [])
  const onMap = shownLegs.filter((l) => l.map_version_id === map.version.id)
  const leg = onMap.find((l) => String(shownLegs.indexOf(l)) === params.get('leg')) ?? onMap[0]
  // Обходной путь нужен редко, поэтому рисуется вместе с подробностями.
  const detour = path?.alternative?.legs.find((l) => l.map_version_id === map.version.id)?.full_polyline ?? null
  const rest = trip?.stops.slice(stop + 1).flatMap((s) => s.legs.filter((l) => l.map_version_id === map.version.id).map((l) => l.full_polyline))
  const here = start?.floor === floor.id ? start : null
  const floorName = (id: string) => space.floors.filter((f) => f.id === id).map((f) => f.name || f.code).join()
  const item = productId && product.data?.id === productId ? product.data : null
  const byId = new Map(map.entities.map((e) => [e.id, e]))
  const rackOf = (id: string | null | undefined) => {
    let e = byId.get(id ?? '')
    while (e && e.kind !== 'rack') e = byId.get(e.parent_id ?? '')
    return e?.id ?? null
  }
  const targetCell = path?.target_cell_id ?? now?.cell_id ?? null
  const shownRack = rackOf(targetCell) ?? rackOf(cell?.id) ?? null
  // На карте выбирается либо стеллаж, либо проход.
  const picked = byId.get(selected ?? '')
  const edge = map.relations.find((r) => r.id === selected)
  const block = blocks.data?.items.find((b) => b.relation_id === selected)
  const title = (id: string) => byId.get(id)?.name || byId.get(id)?.code || ''

  const choose = (p: Pick<Product, 'id'>, place: string | null = null) => {
    setProductId(p.id)
    setPlacementId(place)
    setCell(null)
    setSelected(null)
    setPhoto(false)
    setDetailed(false)
    if (answer.data?.profile && answer.data.profile !== 'walking') setProfileId(answer.data.profile)
  }
  const leave = () => (setProductId(null), setPlacementId(null))
  const toggle = (id: string) => setList((l) => (l!.includes(id) ? l!.filter((x) => x !== id) : l!.length < MAX_LIST ? [...l!, id] : l))
  const collect = (ids: string[]) => (setList(ids.slice(0, MAX_LIST)), setStop(0), setCollecting(true), leave(), setSelected(null))
  const click = (p: Pointer) => {
    const hit = byId.get(p.target ?? '')
    if (picking) {
      setStart(hit && (hit.kind === 'route_node' || hit.kind === 'access_point') ? { floor: floor.id, node: hit.id } : { floor: floor.id, point: p.world })
      setPicking(false)
      return
    }
    setSelected(p.target && (hit?.kind === 'rack' || !hit) ? p.target : null)
  }

  const items = q ? (answer.data?.products ?? []) : (all.data?.items ?? [])
  const reply = q && !answer.loading ? answer.data : null
  const enter = () => {
    if (reply?.intent === 'collect' && reply.products.length) collect(reply.products.map((p) => p.id))
    else if (!list && items.length && !answer.loading) choose(items[0]!)
  }

  const starting = (
    <div className="field from">
      <span>Откуда идём</span>
      <select aria-label="Откуда идём" value={!start ? '' : !here ? 'away' : 'node' in here ? here.node : 'point'} onChange={(e) => setStart(e.target.value ? { floor: floor.id, node: e.target.value } : null)}>
        <option value="">Выберите место</option>
        {here && 'point' in here && <option value="point">Точка на плане</option>}
        {start && !here && <option value="away" disabled>Другой этаж: {floorName(start.floor)}</option>}
        <optgroup label="Места">{nodes.filter((n) => n.name).map((n) => <option key={n.id} value={n.id}>{n.name}</option>)}</optgroup>
        <optgroup label="Другие точки">{nodes.filter((n) => !n.name).map((n) => <option key={n.id} value={n.id}>{n.code}</option>)}</optgroup>
      </select>
      <button type="button" aria-pressed={picking} onClick={() => (setPicking(!picking), setMode('2d'))}><Icon name="pin" />Я здесь</button>
    </div>
  )
  const walking = profiles.length > 1 && (
    <Segmented label="Как идём" value={walker} onChange={setProfileId} options={profiles.map(([id, p]) => [id, p.title || id] as const)} />
  )
  const asking = (
    <>
      {starting}
      {walking}
      {picking && <Note>Нажмите на плане место, где вы стоите.</Note>}
      {!start && <Note kind="warning">Покажите, где вы: без этого путь не построить.</Note>}
    </>
  )

  return (
    <div className={`workspace${productId || collecting ? ' has-goal' : ''}`}>
      <aside className="panel" aria-label="Поиск и маршрут">
        {collecting ? (
          <Picking tour={trip} error={stale ? null : tour.error} loading={tour.loading} onRetry={tour.reload} stop={stop} onStop={setStop} asking={asking}
            floorId={floor.id} onFloor={(id, index) => showFloor(id, { leg: String(index) })}
            onClose={() => (setCollecting(false), setStop(0))} onFinish={() => (setCollecting(false), setList(null), setStop(0), notify('Готово, список собран'))} />
        ) : !productId ? (
          <>
            {list && <button type="button" className="link" onClick={() => setList(null)}><Icon name="back" />Обычный поиск</button>}
            <h1>{list ? 'Что собрать?' : 'Что найти?'}</h1>
            <div className="search">
              <Icon name="search" size={24} />
              <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && enter()} placeholder="Например: красная краска" aria-label="Поиск предмета" autoFocus maxLength={300} />
            </div>
            {!list && (
              <div className="find-actions">
                {can.operate && <button type="button" onClick={() => setPhoto(true)}><Icon name="camera" />По фото</button>}
                <button type="button" onClick={() => setList([])}><Icon name="list" />Собрать список</button>
              </div>
            )}
            {!q && !list && (
              <div className="examples" role="group" aria-label="Примеры вопросов">
                {examples(map.addresses, terms.rack).map((text) => <button key={text} type="button" onClick={() => setQuery(text)}>{text}</button>)}
              </div>
            )}
            <section aria-label="Результаты поиска">
              <ErrorNote error={answer.error ?? all.error} onRetry={() => (answer.reload(), all.reload())} />
              {reply && (reply.intent !== 'find' || items.length < 2) && <p className="answer" role="status">{reply.text}</p>}
              <Corrected found={reply} />
              {reply?.intent === 'collect' && reply.products.length > 0 && !list && (
                <button type="button" className="primary big" onClick={() => collect(reply.products.map((p) => p.id))}><Icon name="list" />Собрать эти предметы</button>
              )}
              {reply?.cells.length ? (
                <div className="examples">{reply.cells.map((c) => <button key={c.cell_id} type="button" onClick={() => setSelected(rackOf(c.cell_id))}>{c.spoken}</button>)}</div>
              ) : null}
              <ul className="results">
                {items.map((p) => (
                  <li key={p.id}>
                    <ItemRow product={p} pressed={list ? list.includes(p.id) : undefined} onClick={() => (list ? toggle(p.id) : choose(p))} note={reply?.intent === 'count' ? `всего ${p.total_quantity} шт.` : undefined} />
                  </li>
                ))}
              </ul>
              {!q && all.data?.total === 0 && (
                <Empty title="Здесь пока нет предметов">
                  <p>Добавьте первый предмет, и его можно будет искать.</p>
                  <button type="button" onClick={() => go('catalog')}>Перейти к предметам</button>
                </Empty>
              )}
            </section>
            {list && (
              <div className="sticky">
                <button type="button" className="primary big" disabled={!list.length} onClick={() => collect(list)}>
                  {list.length ? `Построить обход: ${plural(list.length, 'предмет', 'предмета', 'предметов')}` : 'Отметьте предметы'}
                </button>
              </div>
            )}
          </>
        ) : (
          <>
            <button type="button" className="link" onClick={leave}><Icon name="back" />К поиску</button>
            <ErrorNote error={product.error} onRetry={product.reload} />
            {item && (
              <section className="card-head" aria-label="Карточка предмета">
                <Tile id={item.image_id} big />
                <div><h2>{item.name}</h2><p className="muted">{terms.sku} {item.sku}</p></div>
              </section>
            )}
            {item && item.placements.length === 0 && (
              <Note kind="warning">Подтверждённого места нет.{item.pending_observations > 0 && ' Есть наблюдение, которое ждёт проверки в разделе «История».'}</Note>
            )}
            {(path || (item && item.placements.length > 0)) && <Plaque product={item} route={path} terms={terms} />}
            {path?.warnings.filter((w) => LOUD.has(w)).map((w) => <Note key={w} kind="warning">{WARNING[w]}</Note>)}
            {item && item.placements.length > 1 && <Places product={item} placementId={placementId} onPlacement={setPlacementId} />}
            {asking}
            {wanted && route.error && !stale ? <ErrorNote error={route.error} onRetry={route.reload} /> : null}
            {path && (
              <section aria-label="Маршрут">
                {space.floors.length > 1 && (path.legs.length > 1 || !leg) && (
                  <div className="legs" role="group" aria-label="Этажи маршрута">
                    {path.legs.map((l, i) => (
                      <button key={i} type="button" aria-pressed={l === leg} onClick={() => showFloor(l.floor_id, { leg: String(i) })}>{l.floor}<small>{metres(l.total_distance_m)}</small></button>
                    ))}
                  </div>
                )}
                <div className="row"><h3>Как пройти</h3><Speak steps={path.steps} /></div>
                <Steps steps={path.steps} floor={leg?.floor} />
              </section>
            )}
            {can.operate && item && <button type="button" onClick={() => setObserving(true)}><Icon name="edit" />Предмет лежит не там</button>}
            {item && <More open={detailed} onOpen={setDetailed} product={item} route={path} detour={detour !== null && JSON.stringify(detour) !== JSON.stringify(leg?.full_polyline)} />}
          </>
        )}
      </aside>

      <section className="stage">
        <div className="stage-bar is-floating">
          <Segmented value={mode} onChange={setMode} label="Вид карты" options={[['2d', 'План'], ['3d', 'Объём']]} />
          {!map.version.frame.scale_verified && <span className="pill" title="Масштаб карты не подтверждён измерением на месте">{map.version.frame.unit === 'm' ? 'Масштаб не проверен' : 'Масштаб неизвестен'}</span>}
          {blocks.data && blocks.data.items.length > 0 && <span className="pill is-warning">Закрыто проходов: {blocks.data.items.length}</span>}
        </div>
        {mode === '2d' ? (
          <MapCanvas
            doc={map}
            label="План помещения"
            calm={!picking}
            crosshair={picking}
            route={leg || detour || rest?.length ? { polyline: leg?.full_polyline ?? [], alternative: detailed ? detour : null, rest } : null}
            blocked={new Set(blocks.data?.items.map((b) => b.relation_id))}
            startId={here && 'node' in here ? here.node : null}
            targetId={rackOf(targetCell)}
            selected={selected}
            onClick={click}
            overlay={(project) => (
              <>
                {here && 'point' in here && <Here at={project(here.point)} />}
                {trip?.stops.map((s, i) => {
                  const last = s.legs.at(-1)!
                  if (last.map_version_id !== map.version.id) return null
                  const [x, y] = project(last.full_polyline.at(-1)!)
                  return <g key={s.placement_id} className={`stop${i === stop ? ' is-now' : i < stop ? ' is-done' : ''}`}><circle cx={x} cy={y} r={14} /><text x={x} y={y + 5}>{i + 1}</text></g>
                })}
              </>
            )}
          />
        ) : (
          <Suspense fallback={<p className="loading">Загрузка вида…</p>}>
            <Scene3D doc={map} route={leg?.full_polyline ?? null} alternative={detailed ? detour : null}
              startLabel={leg && leg !== shownLegs[0] ? 'Отсюда' : 'Вы здесь'} goalLabel={leg?.transition ? leg.transition.code : 'Цель'}
              start={here && 'point' in here ? here.point : null} targetCellId={targetCell} onPickRack={setSelected} />
          </Suspense>
        )}
      </section>

      {(edge || picked || shownRack) && (
        <aside className="panel side" aria-label="Подробности">
          {edge && (
            <Passage key={edge.id} title={`${title(edge.source_id)} — ${title(edge.target_id)}`} block={block} editable={can.operate} relationId={edge.id}
              onChanged={(text) => (setTick((t) => t + 1), notify(text))} onClose={() => setSelected(null)} />
          )}
          {(picked || shownRack) && <RackView rackId={picked?.id ?? shownRack!} target={targetCell} onPick={setCell} revision={tick} />}
          {cell && (
            <section>
              <h3>{spokenLine(map.addresses[cell.id]!, terms)}</h3>
              {cell.contents.length === 0 && <p className="muted">По подтверждённым данным здесь пусто.</p>}
              <ul className="results">
                {cell.contents.map((c) => (
                  <li key={c.id}><button type="button" onClick={() => (setCollecting(false), choose({ id: c.product_id }, c.id))}><span className="what"><b>{c.name}</b></span><span className="spacer" /><span>{c.quantity} шт.</span></button></li>
                ))}
              </ul>
              <button type="button" onClick={() => setPrinting(cell)}><Icon name="print" />Метка QR для этого места</button>
            </section>
          )}
        </aside>
      )}
      {photo && <PhotoFind onClose={() => setPhoto(false)} onChoose={choose} />}
      {printing && <LabelDialog subject="cell" id={printing.id} title={printing.address} detail={space.name} onClose={() => setPrinting(null)} />}
      {observing && item && (
        <ObservationForm product={item} onClose={() => setObserving(false)} onSaved={() => (setObserving(false), setTick((t) => t + 1), refresh(), notify('Записано. Место изменится после проверки в «Истории»'))} />
      )}
    </div>
  )
}

/** Предупреждения, из-за которых предмета может не оказаться на месте. Остальные собраны в «Подробнее». */
const LOUD = new Set(['PENDING_OBSERVATION', 'LOCATION_STALE', 'SCALE_UNKNOWN', 'ACCESS_FROM_BACK'])

function examples(addresses: Record<string, { rack: string }>, rack: string): string[] {
  const code = Object.values(addresses)[0]?.rack
  return ['где свободное место', ...(code ? [`что на ${rack === 'Шкаф' ? 'шкафу' : 'стеллаже'} ${code}`] : []), 'что давно не проверяли', 'что изменилось за неделю']
}

function Here({ at: [x, y] }: { at: XY }) {
  return <g><circle cx={x} cy={y} r={10} className="here" /><text x={x} y={y - 16}>Вы здесь</text></g>
}

/** Главный ответ: где лежит и сколько идти. */
function Plaque({ product, route, terms }: { product: Product | null; route: Route | null; terms: Record<string, string> & Parameters<typeof spoken>[1] }) {
  const { space } = useApp()
  const place = product?.placements.find((p) => p.cell_id === route?.target_cell_id) ?? product?.placements[0]
  const address = route?.target_address ?? place?.address
  if (!address) return <Note kind="warning">Место есть в памяти, но его нет на действующем плане.</Note>
  const { rack, rest } = spoken(address, terms)
  return (
    <div className="plaque" aria-label="Где лежит" role="group">
      <span className="where">{rack}</span>
      <span className="cell">{rest}</span>
      {route && <span className="far"><strong data-testid="distance">{metres(route.total_distance_m)}</strong><span>идти</span></span>}
      <span className="extra">
        <span className="code">{address.text}</span>
        {route && space.floors.length > 1 && <span>{route.target_floor}</span>}
        {place && <span>{place.instance ? place.instance.label || place.instance.external_id : `${place.quantity} шт.`}{place.position && `, ${POSITION[place.position]}`}</span>}
      </span>
    </div>
  )
}

function Places({ product, placementId, onPlacement }: { product: Product; placementId: string | null; onPlacement: (id: string | null) => void }) {
  const { space, profile } = useApp()
  return (
    <section aria-label="Где лежит предмет">
      <h3>Лежит в {product.placements.length} местах</h3>
      <ul className="places">
        <li><label><input type="radio" name="place" checked={placementId === null} onChange={() => onPlacement(null)} /> Ближайшее</label></li>
        {product.placements.map((p) => (
          <li key={p.id}>
            <label>
              <input type="radio" name="place" checked={placementId === p.id} onChange={() => onPlacement(p.id)} />
              <span className="address">{placeText(p, space, profile.terms)}</span>
              <span className="muted">{p.instance ? p.instance.label || p.instance.external_id : `${p.quantity} шт.`}</span>
            </label>
          </li>
        ))}
      </ul>
    </section>
  )
}

const TURN: Record<string, IconName> = { left: 'left', right: 'right', back: 'turn' }

export function Steps({ steps, floor }: { steps: Step[]; floor?: string }) {
  return (
    <ol className="steps">
      {steps.map((s, i) => (
        <li key={i} className={`${s.type}${floor && s.floor !== floor ? ' is-away' : ''}`}>
          <span className="turn"><Icon name={s.type === 'shelf' ? 'shelf' : s.type === 'transition' ? 'stairs' : TURN[s.turn ?? ''] ?? 'straight'} /></span>
          <span>{s.text.replace(/(\d) м/g, '$1\u00a0м')}</span>
        </li>
      ))}
    </ol>
  )
}

/** Голос только из установленных на устройстве: сетевые голоса отправили бы текст наружу. */
export function Speak({ steps }: { steps: Step[] }) {
  const [voice, setVoice] = useState<SpeechSynthesisVoice | null>(null)
  useEffect(() => {
    if (!('speechSynthesis' in window)) return
    const read = () => setVoice(speechSynthesis.getVoices().find((v) => v.localService && v.lang.startsWith('ru')) ?? null)
    read()
    speechSynthesis.addEventListener('voiceschanged', read)
    return () => (speechSynthesis.removeEventListener('voiceschanged', read), speechSynthesis.cancel())
  }, [])
  if (!voice) return null
  const say = () => {
    speechSynthesis.cancel()
    const speech = new SpeechSynthesisUtterance(steps.map((s) => s.text.replace(/(\d) м(?![а-я])/g, '$1 метров')).join('. '))
    speech.voice = voice
    speech.lang = voice.lang
    speechSynthesis.speak(speech)
  }
  return <button type="button" className="quiet" onClick={say}><Icon name="sound" />Прочитать вслух</button>
}

function More({ product, route, detour, open, onOpen }: { open: boolean; onOpen: (open: boolean) => void; product: Product; route: Route | null; detour: boolean }) {
  const { profile, space } = useApp()
  const label = (key: string) => profile.attributes.find((a) => a.key === key)?.label ?? key
  return (
    <details className="more" open={open} onToggle={(e) => onOpen(e.currentTarget.open)}>
      <summary>Подробнее</summary>
      {product.description && <p>{product.description}</p>}
      <dl>
        {product.category && <div><dt>Категория</dt><dd>{product.category}</dd></div>}
        {Object.entries(product.attributes).map(([k, v]) => <div key={k}><dt>{label(k)}</dt><dd>{v}</dd></div>)}
      </dl>
      {product.placements.map((p) => <p key={p.id} className="muted">{placeText(p, space, profile.terms)}: подтверждено {when(p.last_verified_at)}, {SOURCE[p.source] ?? p.source}</p>)}
      {route && (
        <>
          {route.clearance.required_m !== null && route.clearance.narrowest_m !== null && (
            <p className="muted">Самое узкое место: до препятствия {metres(route.clearance.narrowest_m)} от линии пути, нужно не меньше {metres(route.clearance.required_m)}.</p>
          )}
          {route.alternative && <p className="muted">Обходной путь: {metres(route.alternative.total_distance_m)}, {detour ? 'показан пунктиром' : 'отличается на другом этаже'}.</p>}
          {route.warnings.filter((w) => !LOUD.has(w)).map((w) => <p key={w} className="muted">{WARNING[w] ?? w}.</p>)}
        </>
      )}
    </details>
  )
}

function Passage({ title, relationId, block, editable, onChanged, onClose }: { title: string; relationId: string; block?: Block; editable: boolean; onChanged: (text: string) => void; onClose: () => void }) {
  const { space } = useApp()
  const [reason, setReason] = useState('')
  const [error, setError] = useState<unknown>(null)
  const act = async () => {
    try {
      if (block) await api.delete(`/spaces/${space.id}/blocks/${relationId}`)
      else await api.post(`/spaces/${space.id}/blocks`, { relation_id: relationId, reason })
      setError(null)
      onChanged(block ? 'Проход открыт, путь пересчитан' : 'Проход закрыт, путь пересчитан')
    } catch (e) {
      setError(e)
    }
  }
  return (
    <section className="passage" aria-label="Проход">
      <div className="row"><h3>Проход</h3><button type="button" className="quiet icon-only" onClick={onClose} aria-label="Закрыть панель прохода"><Icon name="close" /></button></div>
      <p>{title}</p>
      {block ? <Note kind="warning">Закрыт {when(block.blocked_at)}{block.reason && `: ${block.reason}`}</Note> : <p className="muted">Сейчас открыт</p>}
      {editable && !block && <Field label="Причина закрытия"><input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} /></Field>}
      {editable && <button type="button" onClick={act}>{block ? 'Открыть проход' : 'Закрыть проход'}</button>}
      <ErrorNote error={error} />
    </section>
  )
}
