import { useApp } from '../app-context'
import { api, useLoad } from '../lib/api'
import type { Product } from '../lib/types'
import { ErrorNote, Note } from '../ui'
import { ItemRow } from './ProductSearch'

interface Stats {
  products: number
  products_without_place: number
  unplaced_products: Product[]
  open_placements: number
  stale_placements: number
  stale_products: Product[]
  stale_after_days: number
  cells: number
  occupied_cells: number
  racks: { rack: string; cells: number; occupied: number }[]
  observations: Record<'pending' | 'confirmed' | 'rejected', number>
  blocked_passages: number
}

/** Обзор отвечает на вопрос «что требует внимания», а не перечисляет счётчики. */
export function Analytics() {
  const { space, go } = useApp()
  const stats = useLoad((s) => api.get<Stats>(`/spaces/${space.id}/analytics`, {}, s), [space.id, space.event_seq])
  if (!stats.data) return stats.error ? <ErrorNote error={stats.error} onRetry={stats.reload} /> : <p className="loading">Загрузка…</p>
  const d = stats.data
  const calm = !d.observations.pending && !d.products_without_place && !d.stale_placements && !d.blocked_passages
  const figure = (value: number, text: string, warn: boolean, open: () => void) => (
    <button type="button" className={`figure${warn && value ? ' is-warning' : ''}`} onClick={open}><strong>{value}</strong><span>{text}</span></button>
  )
  const list = (title: string, items: Product[], total: number, more: () => void) =>
    items.length > 0 && (
      <section className="box">
        <h2>{title}</h2>
        <ul className="results">{items.map((p) => <li key={p.id}><ItemRow product={p} onClick={() => go('catalog', { product: p.id })} /></li>)}</ul>
        {total > items.length && <button type="button" onClick={more}>Показать все: {total}</button>}
      </section>
    )
  return (
    <div className="page">
      <div className="page-head"><h1>Обзор</h1></div>
      {calm && <Note kind="ok">Всё в порядке: ничего не ждёт проверки, у каждого предмета есть место, проходы открыты.</Note>}
      <div className="figures">
        {figure(d.observations.pending, 'ждут проверки', true, () => go('memory'))}
        {figure(d.products_without_place, 'предметов без места', true, () => go('catalog', { placed: 'false' }))}
        {figure(d.stale_placements, `мест не проверяли больше ${d.stale_after_days} дней`, true, () => go('navigator', { q: 'что давно не проверяли' }))}
        {figure(d.blocked_passages, 'закрыто проходов', true, () => go('navigator'))}
        {figure(d.products, 'предметов всего', false, () => go('catalog'))}
      </div>
      <div className="columns">
        {list('Без места', d.unplaced_products, d.products_without_place, () => go('catalog', { placed: 'false' }))}
        {list('Давно не проверяли', d.stale_products, d.stale_products.length, () => undefined)}
        <section className="box">
          <h2>Сколько места занято</h2>
          <p className="muted">Занято {d.occupied_cells} из {d.cells}</p>
          <ul className="bars">
            {d.racks.map((r) => (
              <li key={r.rack}><b>{r.rack}</b><span className="meter" aria-hidden="true"><span style={{ width: `${(r.occupied / r.cells) * 100}%` }} /></span><span className="num">{r.occupied} из {r.cells}</span></li>
            ))}
          </ul>
        </section>
      </div>
      <p className="muted">Это счётчики по сохранённым данным. Оценок и прогнозов здесь нет.</p>
    </div>
  )
}
