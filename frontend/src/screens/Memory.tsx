import { useMemo, useState, type FormEvent } from 'react'
import { useApp } from '../app-context'
import { api, useLoad, useMedia, uuid } from '../lib/api'
import { EVENT, OBSERVATION_STATUS, PLACE_SOURCE, SOURCE, spokenLine, when } from '../lib/format'
import type { ChangeEvent, MapDocument, Observation, Page, PlacementFact, Product } from '../lib/types'
import { Icon } from '../icons'
import { Dialog, Empty, ErrorNote, Field, Note, Segmented } from '../ui'
import { ObservationForm } from './ObservationForm'
import { CellSelect } from './ProductSearch'
import { TimeScale } from './TimeScale'

type Tab = 'observations' | 'events' | 'snapshot'

export function Memory() {
  const { can, notify, refresh } = useApp()
  const [tab, setTab] = useState<Tab>('observations')
  const [creating, setCreating] = useState(false)
  const [tick, setTick] = useState(0)
  const changed = (text: string) => (setTick((t) => t + 1), refresh(), notify(text))
  return (
    <div className="page">
      <div className="page-head">
        <h1>История</h1>
        <Segmented value={tab} onChange={setTab} label="Раздел истории" options={[['observations', 'На проверку'], ['events', 'Что менялось'], ['snapshot', 'Как было на дату']]} />
        {can.operate && <button type="button" className="primary" onClick={() => setCreating(true)}><Icon name="plus" />Сообщить о предмете</button>}
      </div>
      {tab === 'observations' && <Observations tick={tick} onChanged={changed} />}
      {tab === 'events' && <Events tick={tick} />}
      {tab === 'snapshot' && <Snapshot />}
      {creating && <ObservationForm onClose={() => setCreating(false)} onSaved={() => (setCreating(false), changed('Записано и ждёт проверки'))} />}
    </div>
  )
}

function Observations({ tick, onChanged }: { tick: number; onChanged: (text: string) => void }) {
  const { space, can, profile } = useApp()
  const [status, setStatus] = useState<'pending' | 'confirmed' | 'rejected' | ''>('pending')
  const [offset, setOffset] = useState(0)
  const [review, setReview] = useState<Observation | null>(null)
  const list = useLoad((s) => api.get<Page<Observation>>('/observations', { space_id: space.id, status, offset, limit: 30 }, s), [space.id, status, offset, tick])
  return (
    <>
      <Segmented value={status} onChange={(v) => (setStatus(v), setOffset(0))} label="Состояние" options={[['pending', 'Ждут проверки'], ['confirmed', 'Подтверждённые'], ['rejected', 'Отклонённые'], ['', 'Все']]} />
      <ErrorNote error={list.error} onRetry={list.reload} />
      {list.data?.total === 0 && <Empty title={status === 'pending' ? 'Проверять нечего' : 'Записей нет'}><p>Когда кто-то сообщит, что предмет лежит в другом месте, запись появится здесь. Место изменится только после вашего решения.</p></Empty>}
      <ul className="observations">
        {list.data?.items.map((o) => (
          <li key={o.id}>
            <Thumb id={o.media_id} />
            <div>
              <p><b>{o.product.name}</b> <span className="mono">{o.product.sku}</span>{o.instance && <span className="mono"> {o.instance.external_id}</span>}</p>
              <p>{o.kind === 'seen' ? 'Видели здесь: ' : 'Нет на месте: '}<span className="address">{o.address ? spokenLine(o.address, profile.terms) : 'место не указано'}</span></p>
              <small>{when(o.observed_at)}, {SOURCE[o.source] ?? o.source}, записал {o.actor}{o.note && `. ${o.note}`}</small>
            </div>
            <span className={`status is-${o.status}`}>{OBSERVATION_STATUS[o.status]}</span>
            {o.status === 'pending' ? can.operate && <button type="button" onClick={() => setReview(o)}>Проверить</button> : <small>{o.reviewed_by}{o.review_reason && `: ${o.review_reason}`}</small>}
          </li>
        ))}
      </ul>
      {list.data && list.data.total > list.data.items.length && (
        <div className="pager">
          <button type="button" disabled={offset === 0} onClick={() => setOffset(offset - 30)}>Новее</button>
          <button type="button" disabled={list.data.next_offset === null} onClick={() => setOffset(offset + 30)}>Раньше</button>
        </div>
      )}
      {review && <Review key={review.id} observation={review} onClose={() => setReview(null)} onDone={(text) => (setReview(null), onChanged(text))} />}
    </>
  )
}

function Thumb({ id, large }: { id: string | null; large?: boolean }) {
  const url = useMedia(id)
  return url ? <img className={large ? 'photo' : 'thumb'} src={url} alt="Фотография наблюдения" /> : large ? null : <span className="thumb" />
}

type Action = 'verify' | 'move' | 'add' | 'remove'

/** Сравнение подтверждённого состояния с наблюдением. Решение всегда принимает человек. */
function Review({ observation: o, onClose, onDone }: { observation: Observation; onClose: () => void; onDone: (text: string) => void }) {
  const product = useLoad((s) => api.get<Product>(`/products/${o.product.id}`, {}, s), [o.product.id])
  const [cell, setCell] = useState(o.cell_id ?? '')
  const [chosen, setChosen] = useState<Action | null>(null)
  const [origin, setOrigin] = useState('')
  const [instance, setInstance] = useState(o.instance?.id ?? (o.association?.status === 'suggested' ? (o.association.candidates[0]?.instance_id ?? '') : ''))
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [key] = useState(uuid) // один ключ на окно: повторное нажатие после обрыва связи не создаст второе событие

  if (!product.data) return <Dialog title="Наблюдение" onClose={onClose}><ErrorNote error={product.error} onRetry={product.reload} /></Dialog>
  const p = product.data
  const places = p.placements.filter((x) => (x.instance?.id ?? '') === instance)
  const here = places.find((x) => x.cell_id === cell)
  const options: [Action, string][] =
    o.kind === 'not_seen' ? [['remove', 'Списать с этого места']]
      : here ? [['verify', 'Подтвердить: предмет на своём месте'], ...(instance ? [] : ([['add', 'Добавить количество в эту ячейку']] as [Action, string][]))]
        : [...(places.length ? ([['move', 'Перенести сюда']] as [Action, string][]) : []), ...(instance && places.length ? [] : ([['add', 'Добавить как новое место']] as [Action, string][]))]
  const action = options.some(([a]) => a === chosen) ? chosen! : options[0]![0]
  const from = action === 'move' ? (places.find((x) => x.id === origin) ?? (places.length === 1 ? places[0] : undefined)) : here
  const quantity = action === 'add' || (action === 'move' && !from?.instance)

  const run = async (work: () => Promise<unknown>, text: string) => {
    setBusy(true)
    setError(null)
    try {
      await work()
      onDone(text)
    } catch (e) {
      setError(e)
      product.reload()
    } finally {
      setBusy(false)
    }
  }
  const confirm = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void run(
      () => api.post(`/observations/${o.id}/confirm`, {
        action, idempotency_key: key, expected_revision: p.revision, cell_id: cell || null, instance_id: instance || null,
        from_placement_id: action === 'add' ? null : (from?.id ?? null), quantity: quantity ? Number(form.get('quantity')) : null, reason: form.get('reason'),
      }),
      action === 'move' ? 'Перенос подтверждён' : action === 'remove' ? 'Размещение списано' : 'Место подтверждено',
    )
  }
  const reject = (event: React.MouseEvent<HTMLButtonElement>) => {
    const field = event.currentTarget.form!.elements.namedItem('reason') as HTMLInputElement
    if (!field.value.trim()) return setError(new Error('Чтобы отклонить наблюдение, укажите основание'))
    void run(() => api.post(`/observations/${o.id}/reject`, { reason: field.value }), 'Наблюдение отклонено')
  }
  return (
    <Dialog title={o.product.name} onClose={onClose} wide>
      <form onSubmit={confirm}>
        <div className="compare">
          <section>
            <h3>Сейчас в памяти</h3>
            <ul>{p.placements.map((x) => <li key={x.id}><span className="address">{x.address?.text}</span> {x.instance?.external_id ?? `${x.quantity} шт.`}<small>Проверено {when(x.last_verified_at)}</small></li>)}</ul>
            {!p.placements.length && <p className="muted">Места нет</p>}
          </section>
          <section>
            <h3>Что сообщили</h3>
            <p>{o.kind === 'seen' ? 'Найден' : 'Не найден'}: <span className="address">{o.address?.text ?? 'место неизвестно'}</span></p>
            <small>{when(o.observed_at)}, {SOURCE[o.source] ?? o.source}</small>
            {o.decoded?.method === 'look' && <p className="muted">Узнан по виду: совпало деталей {o.decoded.agreeing}. Это не доказательство, проверьте снимок</p>}
            {o.decoded && !o.decoded.method && <p className="muted">Прочитано {o.decoded.format}: <span className="mono">{o.decoded.text}</span>. {PLACE_SOURCE[o.decoded.place]}. Декодер {o.decoded.decoder}</p>}
            {o.note && <p>{o.note}</p>}
            <Thumb id={o.media_id} large />
          </section>
        </div>
        {o.association?.status === 'ambiguous' && !o.instance && <Note kind="warning">Неясно, какой это экземпляр: одинаковых вещей несколько. Выберите вручную.</Note>}
        {p.instances.length > 0 && !o.instance && (
          <Field label="Экземпляр"><select value={instance} onChange={(e) => setInstance(e.target.value)}><option value="">Без метки</option>{p.instances.map((i) => <option key={i.id} value={i.id}>{i.external_id ?? i.label}</option>)}</select></Field>
        )}
        {o.kind === 'seen' && <Field label="Место"><CellSelect value={cell} onChange={setCell} required /></Field>}
        <fieldset className="choices">
          <legend>Что сделать</legend>
          {options.map(([id, text]) => <label key={id} className="check"><input type="radio" name="action" checked={action === id} onChange={() => setChosen(id)} /> {text}</label>)}
        </fieldset>
        {action === 'move' && places.length > 1 && (
          <Field label="Откуда перенесён"><select value={origin} onChange={(e) => setOrigin(e.target.value)} required><option value="">Выберите исходное место</option>{places.map((x) => <option key={x.id} value={x.id}>{x.address?.text}, {x.quantity} шт.</option>)}</select></Field>
        )}
        {quantity && <Field label="Количество"><input key={from?.id ?? action} name="quantity" type="number" min={1} max={action === 'move' ? from?.quantity : 1000000} defaultValue={action === 'move' ? (from?.quantity ?? 1) : 1} required /></Field>}
        <Field label="Основание" hint="Обязательно при отклонении"><input name="reason" maxLength={300} /></Field>
        <ErrorNote error={error} />
        <footer>
          <button type="button" className="danger" disabled={busy} onClick={reject}>Отклонить</button>
          <button className="primary" disabled={busy}>Подтвердить</button>
        </footer>
      </form>
    </Dialog>
  )
}

const facts = (list: PlacementFact[]) => list.map((f) => `${f.address ?? 'вне карты'} (${f.quantity})`).join(', ')

export function EventText({ event }: { event: ChangeEvent }) {
  if (event.kind === 'verified') return <span className="address">{facts(event.after)}</span>
  if (!event.before.length && !event.after.length) return null
  return <span className="address">{event.before.length ? facts(event.before) : 'нет места'} → {event.after.length ? facts(event.after) : 'нет места'}</span>
}

/** Проход по его id в тексте события; на новой карте его может уже не быть. */
function passageName(map: MapDocument | null, reason: string): string | null {
  const passage = map?.relations.find((r) => r.type === 'CONNECTED_TO' && reason.includes(r.id))
  if (!map || !passage) return null
  const name = (id: string) => map.entities.filter((e) => e.id === id).map((e) => e.name || e.code)[0]
  return `${name(passage.source_id)} — ${name(passage.target_id)}`
}

function Events({ tick }: { tick: number }) {
  const { space, map } = useApp()
  const [before, setBefore] = useState<number | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const events = useLoad((s) => api.get<{ items: ChangeEvent[]; next_before_seq: number | null }>('/changes', { space_id: space.id, before_seq: before, limit: 100 }, s), [space.id, before, tick])
  const seen = useLoad((s) => api.get<Page<Observation>>('/observations', { space_id: space.id, limit: 100 }, s), [space.id, tick])
  const items = events.data?.items
  const marks = useMemo(
    () => [
      ...(items ?? []).map((e) => ({ id: e.id, at: e.recorded_at, row: 0, title: `${EVENT[e.kind] ?? e.kind}${e.product ? `: ${e.product.name}` : ''}` })),
      ...(seen.data?.items ?? []).map((o) => ({ id: o.id, at: o.observed_at, row: 1, title: `Наблюдение: ${o.product.name}` })),
    ],
    [items, seen.data],
  )
  if (!items) return events.error ? <ErrorNote error={events.error} onRetry={events.reload} /> : <p className="loading">Загрузка…</p>
  if (!items.length) return <Empty title="Событий пока нет" />
  return (
    <>
      <TimeScale marks={marks} rows={['Изменения', 'Сообщения']} selected={selected} onSelect={setSelected} />
      <div className="table-wrap"><table className="table">
        <thead><tr><th>№</th><th>Записано</th><th>Событие</th><th>Предмет</th><th>Изменение</th><th>Кто и почему</th></tr></thead>
        <tbody>
          {items.map((e) => (
            <tr key={e.id} className={selected && (selected === e.id || selected === e.evidence_id) ? 'is-selected' : ''} onClick={() => setSelected(e.id)}>
              <td className="num">{e.seq}</td><td>{when(e.recorded_at)}</td><td>{EVENT[e.kind] ?? e.kind}</td>
              <td>{e.product && <>{e.product.name} <span className="mono">{e.product.sku}</span></>}</td>
              <td>{(e.kind === 'passage_blocked' || e.kind === 'passage_opened') ? passageName(map, e.reason) : <EventText event={e} />}</td>
              <td>{e.actor}{e.reason && <small>{e.reason.replace(/ ?\[[0-9a-f-]{36}\]/, '')}</small>}</td>
            </tr>
          ))}
        </tbody>
      </table></div>
      <div className="pager">
        <button type="button" disabled={before === null} onClick={() => setBefore(null)}>К последним</button>
        <button type="button" disabled={!events.data?.next_before_seq} onClick={() => setBefore(events.data!.next_before_seq)}>Раньше</button>
      </div>
    </>
  )
}

interface SnapshotData {
  as_of: string
  event_seq: number
  placements: (PlacementFact & { product: { sku: string; name: string } })[]
}
interface Comparison {
  items: { status: 'moved' | 'added' | 'removed' | 'quantity_changed'; product: { sku: string; name: string }; before: PlacementFact | null; after: PlacementFact | null }[]
  unchanged: number
}
const DIFFERENCE = { moved: 'Перемещён', added: 'Появился', removed: 'Убран', quantity_changed: 'Изменилось количество' }

const local = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)

function Snapshot() {
  const { space } = useApp()
  const [value, setValue] = useState(() => local(new Date()))
  const [now] = useState(() => new Date())
  // Поле хранит минуты; конец минуты включает события, записанные в её пределах.
  const moment = value ? new Date(Math.min(new Date(value).getTime() + 59_999, now.getTime())) : null
  const iso = moment && !Number.isNaN(moment.getTime()) ? moment.toISOString() : null
  const state = useLoad(async (s) => (iso ? api.get<SnapshotData>('/snapshots', { space_id: space.id, as_of: iso }, s) : null), [space.id, iso])
  const compared = useLoad(async (s) => (iso ? api.get<Comparison>('/snapshots/compare', { space_id: space.id, start: iso, end: now.toISOString() }, s) : null), [space.id, iso])
  return (
    <>
      <Field label="Состояние на"><input type="datetime-local" value={value} max={local(now)} onChange={(e) => setValue(e.target.value)} /></Field>
      <p className="muted">Показано то, что было подтверждено в системе к этому моменту. Наблюдения, записанные позже, прошлое не меняют.</p>
      <ErrorNote error={state.error ?? compared.error} onRetry={() => (state.reload(), compared.reload())} />
      <h2>Что изменилось с тех пор</h2>
      {compared.data && (compared.data.items.length === 0 ? <p className="muted">Различий нет, совпадает размещений: {compared.data.unchanged}.</p> : (
        <div className="table-wrap"><table className="table"><tbody>{compared.data.items.map((c, i) => (
          <tr key={i}><td>{DIFFERENCE[c.status]}</td><td>{c.product.name} <span className="mono">{c.product.sku}</span></td><td className="address">{c.before ? facts([c.before]) : 'нет места'} → {c.after ? facts([c.after]) : 'нет места'}</td></tr>
        ))}</tbody></table></div>
      ))}
      <h2>Размещения на дату</h2>
      {state.data && (state.data.placements.length === 0 ? <Empty title="На эту дату подтверждённых размещений не было" /> : (
        <div className="table-wrap"><table className="table">
          <thead><tr><th>Артикул</th><th>Предмет</th><th>Место</th><th>Количество</th></tr></thead>
          <tbody>{state.data.placements.map((p) => <tr key={p.id}><td className="mono">{p.product.sku}</td><td>{p.product.name}</td><td className="address">{p.address}</td><td className="num">{p.quantity}</td></tr>)}</tbody>
        </table></div>
      ))}
    </>
  )
}
