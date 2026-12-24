import { useMemo, useState } from 'react'
import type { Content } from '../lib/draft'
import { KIND } from '../lib/format'
import type { Entity } from '../lib/types'

const ORDER = ['zone', 'rack', 'section', 'level', 'cell', 'access_point', 'route_node', 'wall', 'obstacle']
const collator = new Intl.Collator('ru', { numeric: true })

/** Иерархия этажа. Служит и клавиатурной заменой выбору объектов мышью на холсте. */
export function Tree({ content, selected, onSelect }: { content: Content; selected: string | null; onSelect: (id: string) => void }) {
  const [filter, setFilter] = useState('')
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set())
  const children = useMemo(() => {
    const map = new Map<string | null, Entity[]>()
    for (const e of content.entities.values()) map.set(e.parent_id, [...(map.get(e.parent_id) ?? []), e])
    for (const list of map.values()) list.sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind) || collator.compare(a.code, b.code))
    return map
  }, [content.entities])
  const revealed = useMemo(() => {
    const set = new Set(open)
    for (let e = content.entities.get(selected ?? ''); e?.parent_id; e = content.entities.get(e.parent_id)) set.add(e.parent_id)
    return set
  }, [open, selected, content.entities])

  const row = (e: Entity, nested: boolean) => {
    const inner = children.get(e.id) ?? []
    const expanded = revealed.has(e.id)
    return (
      <li key={e.id}>
        <div className={`tree-row${selected === e.id ? ' is-selected' : ''}`}>
          {nested && inner.length > 0 ? (
            <button type="button" className="quiet twist" aria-expanded={expanded} aria-label={`${expanded ? 'Свернуть' : 'Развернуть'} ${e.code}`}
              onClick={() => setOpen((s) => { const n = new Set(s); if (expanded) n.delete(e.id); else n.add(e.id); return n })}>{expanded ? '▾' : '▸'}</button>
          ) : <span className="twist" />}
          <button type="button" className="tree-name" aria-current={selected === e.id || undefined} onClick={() => onSelect(e.id)}>
            <b>{e.name || e.code}</b> <small>{e.name ? e.code : KIND[e.kind]}</small>
          </button>
        </div>
        {nested && expanded && inner.length > 0 && <ul>{inner.map((c) => row(c, true))}</ul>}
      </li>
    )
  }
  const text = filter.trim().toLowerCase()
  const found = text ? [...content.entities.values()].filter((e) => `${e.code} ${e.name} ${KIND[e.kind]}`.toLowerCase().includes(text)).slice(0, 100) : null
  return (
    <section className="tree" aria-label="Иерархия помещения">
      <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Найти объект карты" aria-label="Найти объект карты" />
      {content.entities.size === 0 && <p className="muted">Карта пуста. Загрузите план или начните с контура помещения.</p>}
      <ul>{found ? found.map((e) => row(e, false)) : (children.get(null) ?? []).map((e) => row(e, true))}</ul>
    </section>
  )
}
