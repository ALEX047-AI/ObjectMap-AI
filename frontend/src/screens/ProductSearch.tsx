import { useEffect, useState } from 'react'
import { useApp } from '../app-context'
import { Icon } from '../icons'
import { api, useLoad } from '../lib/api'
import { spokenLine } from '../lib/format'
import { Tile } from './Thumb'
import type { Found, Placement, Product, Profile, Space } from '../lib/types'

export function useDebounced<T>(value: T, delay = 200): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return settled
}

export function useSearch(query: string, limit = 20) {
  const { space } = useApp()
  const q = useDebounced(query.trim())
  return useLoad((s) => api.get<Found>('/search', { space_id: space.id, q, limit }, s), [space.id, q, limit, space.event_seq])
}

/** Адрес места; этаж назван, когда их в пространстве несколько. */
export function placeText(p: Pick<Placement, 'address' | 'floor_id'>, space: Space, terms: Profile['terms']): string {
  if (!p.address) return 'вне действующей карты'
  const floor = space.floors.length > 1 && space.floors.find((f) => f.id === p.floor_id)
  const place = spokenLine(p.address, terms)
  return floor ? `${floor.name || floor.code}: ${place}` : place
}

export function placesText(p: Product, space: Space, terms: Profile['terms']): string {
  if (!p.placements.length) return 'место не подтверждено'
  const [first] = p.placements
  const rest = p.placements.length - 1
  return `${placeText(first!, space, terms)}${rest ? ` и ещё ${rest}` : ''}`
}

/** Строка предмета: картинка, название, где лежит, сколько. */
export function ItemRow({ product: p, note, pressed, onClick }: { product: Product; note?: string; pressed?: boolean; onClick: () => void }) {
  const { space, profile } = useApp()
  return (
    <button type="button" className="item" aria-pressed={pressed} onClick={onClick}>
      {pressed !== undefined && <span className="mark"><Icon name="check" size={18} /></span>}
      <Tile id={p.image_id} />
      <span className="what">
        <b>{p.name}</b>
        <span className={p.placements.length ? 'place' : 'place is-unknown'}>{placesText(p, space, profile.terms)}</span>
        {note && <small>{note}</small>}
      </span>
      <span className="count"><span className="code">{p.sku}</span></span>
    </button>
  )
}

/** Честная пометка: показанное похоже на запрос, но не совпадает с ним. */
export function Corrected({ found }: { found: Pick<Found, 'corrected'> | null }) {
  if (!found?.corrected) return null
  return <p className="muted">{found.corrected.kind === 'layout' ? `Показано по запросу «${found.corrected.query}»` : 'Точного совпадения нет. Похожие предметы'}</p>
}

/** Выбор предмета в формах. */
export function ProductPicker({ value, onChange }: { value: Product | null; onChange: (p: Product | null) => void }) {
  const { space, profile } = useApp()
  const [query, setQuery] = useState('')
  const found = useSearch(query, 8)
  if (value) {
    return (
      <div className="picked">
        <span><b>{value.sku}</b> {value.name}</span>
        <button type="button" onClick={() => onChange(null)}>Изменить</button>
      </div>
    )
  }
  return (
    <div className="picker">
      <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Артикул или название" aria-label="Поиск предмета" />
      <Corrected found={found.data} />
      <ul>
        {found.data?.items.map((p) => (
          <li key={p.id}><button type="button" onClick={() => onChange(p)}><b>{p.sku}</b> {p.name} <small>{placesText(p, space, profile.terms)}</small></button></li>
        ))}
        {found.data?.items.length === 0 && <li className="muted">Ничего не найдено</li>}
      </ul>
    </div>
  )
}

/** Все ячейки действующей карты, сгруппированные по стеллажам. */
export function CellSelect({ value, onChange, required, empty = 'Выберите ячейку' }: { value: string; onChange: (id: string) => void; required?: boolean; empty?: string }) {
  const { map } = useApp()
  const groups = new Map<string, [string, string][]>()
  const collator = new Intl.Collator('ru', { numeric: true })
  for (const [id, a] of Object.entries(map?.addresses ?? {}).sort((x, y) => collator.compare(x[1].text, y[1].text))) {
    groups.set(a.rack, [...(groups.get(a.rack) ?? []), [id, a.text]])
  }
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} required={required} aria-label="Ячейка">
      <option value="">{empty}</option>
      {[...groups].map(([rack, cells]) => (
        <optgroup key={rack} label={rack}>{cells.map(([id, text]) => <option key={id} value={id}>{text}</option>)}</optgroup>
      ))}
    </select>
  )
}
