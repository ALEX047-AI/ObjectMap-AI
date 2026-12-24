import { useState, type FormEvent } from 'react'
import { useApp } from '../app-context'
import { api, download, uuid, useLoad, useMedia } from '../lib/api'
import { plural, POSITION, SOURCE, when } from '../lib/format'
import type { Found, Instance, Placement, Product } from '../lib/types'
import { Icon } from '../icons'
import { Dialog, Empty, ErrorNote, Field, Note } from '../ui'
import { LabelDialog, shrink } from './LabelScan'
import { LabelSheet } from './LabelSheet'
import { ObservationForm } from './ObservationForm'
import { CellSelect, Corrected, placesText, placeText, useDebounced } from './ProductSearch'
import { Tile } from './Thumb'

const PAGE = 50

export function Catalog() {
  const { space, profile, can, notify, params } = useApp()
  const [filters, setFilters] = useState({ q: '', category: '', rack: '', level: '', placed: params.get('placed') ?? '' })
  const [narrowing, setNarrowing] = useState(filters.placed !== '')
  const [offset, setOffset] = useState(0)
  const [productId, setProductId] = useState<string | null>(params.get('product'))
  const [dialog, setDialog] = useState<'create' | 'csv' | 'labels' | null>(null)
  const [error, setError] = useState<unknown>(null)
  const settled = useDebounced(filters)
  const list = useLoad((s) => api.get<Found>('/search', { space_id: space.id, ...settled, offset, limit: PAGE }, s), [space.id, settled, offset])
  const facets = useLoad((s) => api.get<{ categories: string[]; racks: string[]; levels: string[] }>(`/spaces/${space.id}/facets`, {}, s), [space.id])
  const set = (patch: Partial<typeof filters>) => (setFilters({ ...filters, ...patch }), setOffset(0))
  const reload = () => (list.reload(), facets.reload())
  const filtered = Object.values(filters).some(Boolean)
  const narrowed = Object.entries(filters).filter(([k, v]) => k !== 'q' && v).length
  const select = (key: 'category' | 'rack' | 'level', label: string, options: string[] = []) => (
    <select aria-label={label} value={filters[key]} onChange={(e) => set({ [key]: e.target.value })}>
      <option value="">{label}: все</option>
      {options.map((o) => <option key={o}>{o}</option>)}
    </select>
  )

  return (
    <div className="workspace">
      <div className="page">
        <div className="page-head">
          <h1>Предметы</h1>
          <details className="menu-pop" onClick={(e) => { if ((e.target as Element).closest('button')) e.currentTarget.open = false }}>
            <summary>Таблица и метки</summary>
            <div>
              <button type="button" onClick={async () => { try { download(await api.blob(`/spaces/${space.id}/export.csv`), 'objectmap-catalog.csv') } catch (e) { setError(e) } }}><Icon name="down" />Скачать таблицу</button>
              {can.operate && <button type="button" onClick={() => setDialog('csv')}><Icon name="up" />Загрузить таблицу</button>}
              {(list.data?.total ?? 0) > 0 && <button type="button" onClick={() => setDialog('labels')}><Icon name="print" />Напечатать метки</button>}
            </div>
          </details>
          {can.operate && <button type="button" className="primary" onClick={() => setDialog('create')}><Icon name="plus" />Добавить предмет</button>}
        </div>
        <div className="row">
          <div className="search" style={{ flex: 1 }}>
            <Icon name="search" size={24} />
            <input type="search" placeholder="Название, артикул или свойство" aria-label="Поиск по каталогу" value={filters.q} onChange={(e) => set({ q: e.target.value })} />
          </div>
          <button type="button" className="big" aria-pressed={narrowing} onClick={() => setNarrowing(!narrowing)}>Отбор{narrowed > 0 && `: ${narrowed}`}</button>
        </div>
        {narrowing && (
          <div className="filters">
            {select('category', 'Категория', facets.data?.categories)}
            {select('rack', profile.terms.rack, facets.data?.racks)}
            {select('level', 'Полка', facets.data?.levels)}
            <select aria-label="Наличие места" value={filters.placed} onChange={(e) => set({ placed: e.target.value })}>
              <option value="">Место: любое</option><option value="true">Место известно</option><option value="false">Без места</option>
            </select>
          </div>
        )}
        <ErrorNote error={error ?? list.error} onRetry={reload} />
        {list.data?.total === 0 && (
          <Empty title={filtered ? 'По этим условиям ничего нет' : 'Предметов пока нет'}>
            {filtered ? <button type="button" onClick={() => set({ q: '', category: '', rack: '', level: '', placed: '' })}>Показать все</button> : <p>Добавьте первый предмет вручную или загрузите готовую таблицу Excel.</p>}
          </Empty>
        )}
        {list.data && list.data.total > 0 && (
          <>
            <Corrected found={list.data} />
            <ul className="results box">
              {list.data.items.map((p) => (
                <li key={p.id}>
                  <button type="button" className="item" aria-pressed={p.id === productId} onClick={() => setProductId(p.id)}>
                    <Tile id={p.image_id} />
                    <span className="what">
                      <b>{p.name}</b>
                      <span className={p.placements.length ? 'place' : 'place is-unknown'}>{placesText(p, space, profile.terms)}</span>
                      {p.pending_observations > 0 && <small className="warn">Ждёт проверки: {p.pending_observations}</small>}
                    </span>
                    <span className="count">{p.total_quantity} шт.<br /><span className="code">{p.sku}</span></span>
                  </button>
                </li>
              ))}
            </ul>
            <div className="pager">
              <span className="muted">{offset + 1}–{offset + list.data.items.length} из {list.data.total}</span>
              <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Назад</button>
              <button type="button" disabled={list.data.next_offset === null} onClick={() => setOffset(list.data!.next_offset!)}>Дальше</button>
            </div>
          </>
        )}
      </div>
      {productId && <Details key={productId} id={productId} onChanged={reload} onClose={() => setProductId(null)} />}
      {dialog === 'create' && <ProductForm onClose={() => setDialog(null)} onSaved={(p) => (setDialog(null), setProductId(p.id), reload(), notify('Предмет добавлен'))} />}
      {dialog === 'labels' && <LabelSheet filters={settled} onClose={() => setDialog(null)} />}
      {dialog === 'csv' && <CsvDialog onClose={() => setDialog(null)} onDone={(text) => (setDialog(null), reload(), notify(text))} />}
    </div>
  )
}

function Details({ id, onChanged, onClose }: { id: string; onChanged: () => void; onClose: () => void }) {
  const { profile, can, go, map, notify, space } = useApp()
  const product = useLoad((s) => api.get<Product>(`/products/${id}`, {}, s), [id])
  const [dialog, setDialog] = useState<{ type: 'edit' | 'place' | 'instance' | 'observe' | 'label' } | { type: 'tag'; instance: Instance } | { type: 'change' | 'remove'; placement: Placement } | null>(null)
  const [error, setError] = useState<unknown>(null)
  const p = product.data
  const image = useMedia(p?.image_id)
  const done = (text: string) => (setDialog(null), setError(null), product.reload(), onChanged(), notify(text))
  if (!p) return <aside className="panel side"><ErrorNote error={product.error} onRetry={product.reload} /></aside>
  const remove = async () => {
    try {
      await api.delete(`/products/${id}`)
      onChanged()
      onClose()
    } catch (e) {
      setError(e)
    }
  }
  return (
    <aside className="panel side" aria-label="Карточка предмета">
      <div className="row"><h2>{p.name}</h2><button type="button" className="quiet icon-only" onClick={onClose} aria-label="Закрыть карточку"><Icon name="close" /></button></div>
      {image && <img className="photo" src={image} alt={p.name} />}
      <p className="muted">{profile.terms.sku} {p.sku}{p.barcodes.length > 0 && `, штрихкод ${p.barcodes.join(', ')}`}</p>
      {p.description && <p>{p.description}</p>}
      <dl>{Object.entries(p.attributes).map(([k, v]) => <div key={k}><dt>{profile.attributes.find((a) => a.key === k)?.label ?? k}</dt><dd>{v}</dd></div>)}</dl>
      <ErrorNote error={error} />
      {map && p.placements.length > 0 && <button type="button" className="primary big" onClick={() => go('navigator', { product: p.id })}><Icon name="pin" />Показать путь</button>}
      <h3>Где лежит</h3>
      {p.placements.length === 0 && <Note kind="warning">Место ещё не указано.</Note>}
      <ul className="places">
        {p.placements.map((x) => (
          <li key={x.id} className="box">
            <span className="address">{placeText(x, space, profile.terms)}</span>
            <span className="row wrap"><span>{x.instance ? x.instance.label || x.instance.external_id : `${x.quantity} шт.`}{x.position && `, ${POSITION[x.position]}`}</span>{x.address && <span className="code">{x.address.text}</span>}</span>
            <small>Проверено {when(x.last_verified_at)}, {SOURCE[x.source] ?? x.source}</small>
            {can.operate && (
              <span className="row">
                <button type="button" onClick={() => setDialog({ type: 'change', placement: x })}>Переместить</button>
                <button type="button" className="quiet danger" onClick={() => setDialog({ type: 'remove', placement: x })}>Списать</button>
              </span>
            )}
          </li>
        ))}
      </ul>
      {can.operate && map && <button type="button" onClick={() => setDialog({ type: 'place' })}><Icon name="plus" />Указать место</button>}
      {!map && <Note kind="warning">Чтобы указывать места, сначала создайте план помещения.</Note>}
      <div className="row wrap">
        {can.operate && <button type="button" onClick={() => setDialog({ type: 'edit' })}><Icon name="edit" />Изменить</button>}
        <button type="button" onClick={() => setDialog({ type: 'label' })}><Icon name="print" />Метка QR</button>
        {can.operate && <button type="button" onClick={() => setDialog({ type: 'observe' })}>Сообщить о предмете</button>}
      </div>
      <Photos product={p} editable={can.operate} onChanged={done} onError={setError} />
      <details className="more" open={p.instances.length > 0}>
        <summary>Отдельные вещи с метками</summary>
        {p.instances.length === 0 && <p className="muted">Сейчас учёт ведётся количеством. Отдельная метка нужна, когда важно знать, какая именно это вещь.</p>}
        <ul className="links">{p.instances.map((i) => <li key={i.id}><span><span className="mono">{i.external_id ?? 'без метки'}</span> {i.label}</span><button type="button" className="link" onClick={() => setDialog({ type: 'tag', instance: i })}>Метка QR</button></li>)}</ul>
        {can.operate && <button type="button" onClick={() => setDialog({ type: 'instance' })}>Добавить вещь с меткой</button>}
      </details>
      {can.operate && p.placements.length === 0 && <button type="button" className="quiet danger" onClick={remove}>Удалить карточку</button>}

      {dialog?.type === 'edit' && <ProductForm product={p} onClose={() => setDialog(null)} onSaved={() => done('Карточка сохранена')} />}
      {dialog?.type === 'label' && <LabelDialog subject="product" id={p.id} title={p.name} detail={p.sku} onClose={() => setDialog(null)} />}
      {dialog?.type === 'tag' && <LabelDialog subject="instance" id={dialog.instance.id} title={p.name} detail={dialog.instance.external_id ?? dialog.instance.label} onClose={() => setDialog(null)} />}
      {dialog?.type === 'observe' && <ObservationForm product={p} onClose={() => setDialog(null)} onSaved={() => done('Записано и ждёт проверки')} />}
      {dialog?.type === 'instance' && <InstanceForm product={p} onClose={() => setDialog(null)} onSaved={() => done('Экземпляр зарегистрирован')} />}
      {dialog?.type === 'place' && <PlacementForm product={p} onClose={() => setDialog(null)} onSaved={() => done('Место добавлено')} />}
      {dialog?.type === 'change' && <PlacementForm product={p} placement={dialog.placement} onClose={() => setDialog(null)} onSaved={() => done('Размещение обновлено')} />}
      {dialog?.type === 'remove' && <RemoveForm product={p} placement={dialog.placement} onClose={() => setDialog(null)} onSaved={() => done('Размещение списано')} />}
    </aside>
  )
}

const MAX_PHOTOS = 8

/** Фотографии, по которым предмет узнаётся без метки. */
function Photos({ product: p, editable, onChanged, onError }: { product: Product; editable: boolean; onChanged: (text: string) => void; onError: (e: unknown) => void }) {
  const { space } = useApp()
  const [busy, setBusy] = useState(false)
  const all = [...(p.image_id ? [p.image_id] : []), ...p.photo_ids]
  const save = async (body: object, text: string) => {
    setBusy(true)
    try {
      await api.patch(`/products/${p.id}`, { expected_revision: p.revision, ...body })
      onChanged(text)
    } catch (e) {
      onError(e)
    } finally {
      setBusy(false)
    }
  }
  const add = async (file: File | undefined) => {
    if (!file) return
    try {
      const media = await api.upload<{ id: string }>(`/spaces/${space.id}/media`, await shrink(file))
      await save(p.image_id ? { photo_ids: [...p.photo_ids, media.id] } : { image_id: media.id }, 'Фото добавлено, предмет будет узнаваться по нему')
    } catch (e) {
      onError(e)
    }
  }
  return (
    <details className="more">
      <summary>Фото для узнавания: {all.length}</summary>
      <p className="muted">Снимите разные стороны предмета. Лучше всего узнаются упаковка, рисунок и надписи.</p>
      <div className="examples">
        {p.photo_ids.map((id) => (
          <span key={id} className="row">
            <Tile id={id} />
            {editable && <button type="button" className="quiet icon-only" disabled={busy} aria-label="Убрать фото" onClick={() => void save({ photo_ids: p.photo_ids.filter((x) => x !== id) }, 'Фото убрано из узнавания')}><Icon name="close" /></button>}
          </span>
        ))}
      </div>
      {editable && all.length <= MAX_PHOTOS && (
        <label className="button"><Icon name="camera" />Добавить фото
          <input type="file" accept="image/png,image/jpeg" className="visually-hidden" disabled={busy} onChange={(e) => (void add(e.target.files?.[0]), (e.target.value = ''))} />
        </label>
      )}
    </details>
  )
}

function useSubmit(onSaved: (p: Product) => void) {
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const submit = (send: (form: FormData) => Promise<unknown>) => async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setBusy(true)
    try {
      onSaved((await send(new FormData(event.currentTarget))) as Product)
    } catch (e) {
      setError(e)
      setBusy(false)
    }
  }
  return { error, busy, submit }
}

function ProductForm({ product, onClose, onSaved }: { product?: Product; onClose: () => void; onSaved: (p: Product) => void }) {
  const { space, profile } = useApp()
  const { error, busy, submit } = useSubmit(onSaved)
  const known = profile.attributes.map((a) => a.key)
  const [rows, setRows] = useState(() => {
    const extra = Object.keys(product?.attributes ?? {}).filter((k) => !known.includes(k))
    return [...known, ...extra].map((key) => ({ id: uuid(), key, value: product?.attributes[key] ?? '' }))
  })
  const send = async (form: FormData) => {
    const image = form.get('image')
    let imageId = product?.image_id ?? null
    if (image instanceof File && image.size) imageId = (await api.upload<{ id: string }>(`/spaces/${space.id}/media`, await shrink(image))).id
    const body = {
      ...Object.fromEntries(['sku', 'name', 'category', 'description'].map((k) => [k, form.get(k)])),
      attributes: Object.fromEntries(rows.filter((r) => r.key.trim() && r.value.trim()).map((r) => [r.key.trim(), r.value.trim()])),
      image_id: imageId,
      barcodes: String(form.get('barcodes') ?? '').split(/[\s,;]+/).filter(Boolean),
    }
    return product ? api.patch(`/products/${product.id}`, { ...body, expected_revision: product.revision }) : api.post(`/spaces/${space.id}/products`, body)
  }
  return (
    <Dialog title={product ? 'Изменить карточку' : 'Новый предмет'} onClose={onClose}>
      <form onSubmit={submit(send)}>
        <div className="grid-2">
          <Field label={profile.terms.sku}><input name="sku" defaultValue={product?.sku} required maxLength={80} autoFocus /></Field>
          <Field label="Категория"><input name="category" defaultValue={product?.category} maxLength={120} /></Field>
        </div>
        <Field label="Название"><input name="name" defaultValue={product?.name} required maxLength={300} /></Field>
        <Field label="Описание"><textarea name="description" defaultValue={product?.description} maxLength={5000} /></Field>
        <Field label="Фотография" hint="По ней предмет можно будет найти без метки"><input name="image" type="file" accept="image/png,image/jpeg" /></Field>
        <details className="more" open={Boolean(product)}>
        <summary>Свойства и штрихкоды</summary>
        {rows.map((r) => {
          const label = profile.attributes.find((a) => a.key === r.key)?.label
          const change = (patch: Partial<typeof r>) => setRows(rows.map((x) => (x.id === r.id ? { ...x, ...patch } : x)))
          return (
            <div key={r.id} className="grid-2 attribute">
              {label ? <span>{label}</span> : <input aria-label="Название свойства" value={r.key} maxLength={60} onChange={(e) => change({ key: e.target.value })} />}
              <input aria-label={label ?? 'Значение свойства'} value={r.value} maxLength={500} onChange={(e) => change({ value: e.target.value })} />
            </div>
          )
        })}
        <button type="button" className="quiet" onClick={() => setRows([...rows, { id: uuid(), key: '', value: '' }])}>Добавить свойство</button>
        <Field label="Штрихкоды товара" hint="EAN или UPC вида предмета, через запятую. Метки отдельных вещей задаются у экземпляров"><input name="barcodes" defaultValue={product?.barcodes.join(', ')} /></Field>
        </details>
        <ErrorNote error={error} />
        <footer><button className="primary" disabled={busy}>Сохранить</button></footer>
      </form>
    </Dialog>
  )
}

function InstanceForm({ product, onClose, onSaved }: { product: Product; onClose: () => void; onSaved: () => void }) {
  const { error, busy, submit } = useSubmit(onSaved)
  return (
    <Dialog title="Новый экземпляр" onClose={onClose}>
      <form onSubmit={submit((f) => api.post(`/products/${product.id}/instances`, { external_id: f.get('external_id') || null, label: f.get('label') }))}>
        <Field label="Уникальная метка" hint="Штрихкод или инвентарный номер именно этой вещи, а не артикул"><input name="external_id" maxLength={120} autoFocus /></Field>
        <Field label="Подпись"><input name="label" maxLength={200} /></Field>
        <ErrorNote error={error} />
        <footer><button className="primary" disabled={busy}>Зарегистрировать</button></footer>
      </form>
    </Dialog>
  )
}

function PlacementForm({ product, placement, onClose, onSaved }: { product: Product; placement?: Placement; onClose: () => void; onSaved: () => void }) {
  const { error, busy, submit } = useSubmit(onSaved)
  const [cell, setCell] = useState(placement?.cell_id ?? '')
  const [instance, setInstance] = useState('')
  const placed = new Set(product.placements.map((p) => p.instance?.id))
  const free = product.instances.filter((i) => !placed.has(i.id))
  const single = Boolean(instance || placement?.instance)
  const send = (f: FormData) => {
    const common = { expected_revision: product.revision, cell_id: cell, quantity: single ? 1 : Number(f.get('quantity')), position: f.get('position') || null, reason: f.get('reason') }
    return placement ? api.patch(`/placements/${placement.id}`, common) : api.post('/placements', { ...common, product_id: product.id, instance_id: instance || null })
  }
  return (
    <Dialog title={placement ? 'Переместить или исправить' : 'Где лежит предмет'} onClose={onClose}>
      <form onSubmit={submit(send)}>
        {placement && <p>Сейчас: <span className="address">{placement.address?.text}</span>, {placement.quantity} шт.</p>}
        {!placement && free.length > 0 && (
          <Field label="Экземпляр"><select value={instance} onChange={(e) => setInstance(e.target.value)}><option value="">Без метки, по количеству</option>{free.map((i) => <option key={i.id} value={i.id}>{i.external_id ?? i.label}</option>)}</select></Field>
        )}
        <Field label="Ячейка"><CellSelect value={cell} onChange={setCell} required /></Field>
        <div className="grid-2">
          <Field label="Количество" hint={placement && cell !== placement.cell_id && !single ? 'Можно перенести часть' : undefined}>
            <input name="quantity" type="number" min={1} max={1000000} defaultValue={placement?.quantity ?? 1} required disabled={single} />
          </Field>
          <Field label="Положение в ячейке"><select name="position" defaultValue={placement?.position ?? ''}><option value="">Не указано</option>{Object.entries(POSITION).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        </div>
        <Field label="Основание"><input name="reason" maxLength={300} /></Field>
        <ErrorNote error={error} />
        <footer><button className="primary" disabled={busy}>Подтвердить</button></footer>
      </form>
    </Dialog>
  )
}

function RemoveForm({ product, placement, onClose, onSaved }: { product: Product; placement: Placement; onClose: () => void; onSaved: () => void }) {
  const { error, busy, submit } = useSubmit(onSaved)
  return (
    <Dialog title="Списать с места" onClose={onClose}>
      <form onSubmit={submit((f) => api.post(`/placements/${placement.id}/remove`, { expected_revision: product.revision, reason: f.get('reason') }))}>
        <p>{product.name}, <span className="address">{placement.address?.text}</span>. Запись закроется, история сохранится.</p>
        <Field label="Причина"><input name="reason" required maxLength={300} autoFocus /></Field>
        <ErrorNote error={error} />
        <footer><button className="danger" disabled={busy}>Списать</button></footer>
      </form>
    </Dialog>
  )
}

interface CsvReport {
  rows: number
  products_created: number
  placements_changed: number
  errors: { line: number; message: string }[]
  applied: boolean
}

function CsvDialog({ onClose, onDone }: { onClose: () => void; onDone: (text: string) => void }) {
  const { space } = useApp()
  const [text, setText] = useState('')
  const [report, setReport] = useState<CsvReport | null>(null)
  const [error, setError] = useState<unknown>(null)
  const send = async (value: string, dry_run: boolean) => {
    setError(null)
    try {
      const result = await api.post<CsvReport>(`/spaces/${space.id}/import.csv`, { text: value, dry_run })
      if (result.applied) onDone(`Загружено: ${plural(result.rows, 'строка', 'строки', 'строк')}`)
      else setReport(result)
    } catch (e) {
      setReport(null)
      setError(e)
    }
  }
  return (
    <Dialog title="Загрузить таблицу" onClose={onClose}>
      <p>Подойдёт файл Excel или CSV. В первой строке нужны заголовки: <b>Артикул</b> и <b>Название</b> обязательно, <b>Категория</b>, <b>Описание</b>, <b>Место</b>, <b>Количество</b> и <b>Метка вещи</b> по желанию. Место пишите кодом с наклейки, например <span className="mono">R2/S1/L3/C4</span>.</p>
      <p className="muted">Сначала программа только проверит файл. Количество станет таким, как в таблице, готовые карточки не переписываются.</p>
      <input type="file" accept=".xlsx,.csv" aria-label="Файл таблицы" onChange={async (e) => {
        const file = e.target.files?.[0]
        if (!file) return
        setError(null)
        try {
          const table = await api.upload<{ text: string }>(`/spaces/${space.id}/table`, file)
          setText(table.text)
          await send(table.text, true)
        } catch (e) {
          setReport(null)
          setError(e)
        }
      }} />
      <ErrorNote error={error} />
      {report && (report.errors.length ? (
        <Note kind="warning">
          <p>Ничего не записано. Исправьте строки и выберите файл снова:</p>
          <ul>{report.errors.map((e) => <li key={e.line}>Строка {e.line}: {e.message}</li>)}</ul>
        </Note>
      ) : <Note>Проверено строк: {report.rows}. Новых карточек: {report.products_created}, изменений мест: {report.placements_changed}.</Note>)}
      <footer><button type="button" className="primary" disabled={!report || report.errors.length > 0} onClick={() => send(text, false)}>Загрузить</button></footer>
    </Dialog>
  )
}
