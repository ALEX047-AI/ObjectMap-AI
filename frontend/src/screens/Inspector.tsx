import type { ReactNode } from 'react'
import { useApp } from '../app-context'
import { uuid } from '../lib/api'
import type { Content } from '../lib/draft'
import { KIND, metres } from '../lib/format'
import { distance } from '../lib/geometry'
import type { Entity, Geometry, Op, Relation, Transition, XY } from '../lib/types'
import { Field, NumberInput } from '../ui'

interface Props {
  content: Content
  entity?: Entity
  relation?: Relation
  metric: boolean
  onEdit: (ops: Op[]) => void
  onSelect: (id: string) => void
  onRemove: () => void
  /** Профили движения этой карты: ключ и название. */
  profiles: [string, string][]
}

const name = (e?: Entity) => (e ? e.name || e.code : '?')
const num = (v: unknown) => (typeof v === 'number' ? v : null)

export function Inspector({ content, entity, relation, metric, onEdit, onSelect, onRemove, profiles }: Props) {
  const { profile } = useApp()
  if (relation) return <Passage {...{ content, relation, metric, onEdit, onRemove, profiles }} />
  if (!entity) return <section><h3>Свойства</h3><p className="muted">Выберите объект на карте или в списке слева.</p></section>

  const put = (patch: Partial<Entity>) => onEdit([{ op: 'upsert_entity', entity: { ...entity, ...patch } }])
  const prop = (key: string, value: unknown) => put({ props: { ...entity.props, [key]: value } })
  const g = entity.geometry
  const shape = (patch: object) => g && put({ geometry: { ...g, ...patch } as Geometry })
  const unit = metric ? 'м' : 'пкс'
  const size = (label: string, value: number | null, commit: (v: number | null) => void, optional = false): ReactNode => (
    <Field key={label} label={label}><NumberInput label={label} value={value} onCommit={(v) => (v !== null || optional) && commit(v)} /></Field>
  )
  const terms = profile.terms
  const title = entity.kind === 'rack' || entity.kind === 'section' || entity.kind === 'level' || entity.kind === 'cell' ? terms[entity.kind] : KIND[entity.kind]
  const zones = [...content.entities.values()].filter((e) => e.kind === 'zone' && e.id !== entity.id)
  const free = !['section', 'level', 'cell'].includes(entity.kind)
  const inner = [...content.entities.values()].filter((e) => e.parent_id === entity.id).length

  return (
    <section aria-label="Свойства">
      <h3>{title} {entity.code}</h3>
      <div className="grid-2">
        <Field label="Код"><input defaultValue={entity.code} key={entity.code} maxLength={60} onBlur={(e) => e.target.value.trim() && e.target.value !== entity.code && put({ code: e.target.value.trim() })} /></Field>
        <Field label="Название"><input defaultValue={entity.name} key={entity.name} maxLength={200} onBlur={(e) => e.target.value !== entity.name && put({ name: e.target.value })} /></Field>
        {(g?.type === 'point' || g?.type === 'box') && [size(`X, ${unit}`, g.x, (x) => shape({ x })), size(`Y, ${unit}`, g.y, (y) => shape({ y }))]}
        {g?.type === 'box' && [
          size(entity.kind === 'rack' ? `Ширина по фронту, ${unit}` : `Ширина, ${unit}`, g.width, (width) => shape({ width })),
          size(`Глубина, ${unit}`, g.depth, (depth) => shape({ depth })),
          size('Поворот, °', g.rotation, (rotation) => shape({ rotation })),
        ]}
        {g?.type === 'polyline' && size(`Толщина, ${unit}`, g.thickness, (thickness) => shape({ thickness }))}
        {['rack', 'wall', 'obstacle'].includes(entity.kind) && size('Высота, м', num(entity.props.height_m), (v) => prop('height_m', v), true)}
        {entity.kind === 'level' && [size('Низ от пола, м', num(entity.props.z_m), (v) => prop('z_m', v), true), size('Высота, м', num(entity.props.height_m), (v) => prop('height_m', v), true)]}
        {(entity.kind === 'section' || entity.kind === 'cell') && [size('Отступ слева, м', num(entity.props.offset_m), (v) => prop('offset_m', v), true), size('Ширина, м', num(entity.props.width_m), (v) => prop('width_m', v), true)]}
      </div>
      {(entity.kind === 'route_node' || entity.kind === 'access_point') && (
        <TransitionField value={entity.props.transition as Transition | undefined} onChange={(v) => {
          const props = { ...entity.props }
          delete props.transition
          put({ props: v ? { ...props, transition: v } : props })
        }} />
      )}
      {entity.kind === 'zone' && (
        <label className="check"><input type="checkbox" checked={entity.props.contour_confirmed === true} onChange={(e) => prop('contour_confirmed', e.target.checked)} /> Контур проверен на месте, выходить за него нельзя</label>
      )}
      {entity.kind === 'rack' && !g && (
        <button type="button" onClick={() => put({ geometry: { type: 'box', x: 0, y: 0, width: 1, depth: 0.5, rotation: 0 } })}>Задать габариты</button>
      )}
      {free && zones.length > 0 && (
        <Field label="Находится в зоне">
          <select value={entity.parent_id ?? ''} onChange={(e) => put({ parent_id: e.target.value || null })}>
            <option value="">Непосредственно на этаже</option>
            {zones.map((z) => <option key={z.id} value={z.id}>{name(z)}</option>)}
          </select>
        </Field>
      )}
      <Links {...{ content, entity, onEdit, onSelect }} />
      <small className="mono">ID {entity.id}</small>
      <button type="button" className="danger" onClick={onRemove}>Удалить{inner > 0 && ' вместе с вложенными'}</button>
    </section>
  )
}

/** Лестница или лифт: точки с одинаковым видом и обозначением на разных этажах соединяются. */
function TransitionField({ value, onChange }: { value?: Transition; onChange: (v: Transition | null) => void }) {
  return (
    <>
      <Field label="Переход между этажами">
        <select value={value?.type ?? ''} onChange={(e) => onChange(e.target.value ? { type: e.target.value as Transition['type'], code: value?.code ?? (e.target.value === 'stairs' ? 'Лестница' : 'Лифт') } : null)}>
          <option value="">Нет</option>
          <option value="stairs">Лестница</option>
          <option value="elevator">Лифт</option>
        </select>
      </Field>
      {value && (
        <Field label="Обозначение перехода" hint="Одинаковое на всех этажах, куда ведёт эта лестница или лифт">
          <input defaultValue={value.code} key={value.code} maxLength={60} onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== value.code && onChange({ ...value, code: e.target.value.trim() })} />
        </Field>
      )}
    </>
  )
}

/** Редактор пространственных связей сущности. */
function Links({ content, entity, onEdit, onSelect }: Pick<Props, 'content' | 'onEdit' | 'onSelect'> & { entity: Entity }) {
  const links = [...content.relations.values()].filter((r) => r.source_id === entity.id || r.target_id === entity.id)
  const canAccess = ['rack', 'section', 'level', 'cell'].includes(entity.kind)
  const options = [...content.entities.values()].filter((e) => e.kind === 'access_point' && !links.some((r) => r.target_id === e.id))
  let inherited: Entity | undefined
  if (canAccess && !links.some((r) => r.type === 'ACCESS_VIA')) {
    for (let e = content.entities.get(entity.parent_id ?? ''); e && !inherited; e = content.entities.get(e.parent_id ?? '')) {
      const link = [...content.relations.values()].find((r) => r.type === 'ACCESS_VIA' && r.source_id === e!.id)
      if (link) inherited = content.entities.get(link.target_id)
    }
  }
  if (!links.length && !canAccess) return null
  return (
    <div className="links">
      <h4>Связи</h4>
      <ul>
        {links.map((r) => {
          const other = content.entities.get(r.source_id === entity.id ? r.target_id : r.source_id)
          return (
            <li key={r.id}>
              <button type="button" className="link" onClick={() => onSelect(r.type === 'CONNECTED_TO' ? r.id : other!.id)}>
                {r.type === 'CONNECTED_TO' ? 'Проход к' : r.source_id === entity.id ? 'Доступ через' : 'Даёт доступ к'} «{name(other)}»
              </button>
              <button type="button" className="quiet" aria-label={`Удалить связь с ${name(other)}`} onClick={() => onEdit([{ op: 'delete_relation', id: r.id }])}>✕</button>
            </li>
          )
        })}
      </ul>
      {inherited && <p className="muted">Доступ через «{name(inherited)}», задан для стеллажа целиком.</p>}
      {canAccess && options.length > 0 && (
        <select value="" aria-label="Добавить подход" onChange={(e) => onEdit([{ op: 'upsert_relation', relation: { id: uuid(), type: 'ACCESS_VIA', source_id: entity.id, target_id: e.target.value, props: {} } }])}>
          <option value="">Добавить подход…</option>
          {options.map((o) => <option key={o.id} value={o.id}>{name(o)}</option>)}
        </select>
      )}
    </div>
  )
}

function Passage({ content, relation, metric, onEdit, onRemove, profiles }: Pick<Props, 'content' | 'metric' | 'onEdit' | 'onRemove' | 'profiles'> & { relation: Relation }) {
  const [a, b] = [content.entities.get(relation.source_id), content.entities.get(relation.target_id)]
  const set = (patch: Record<string, unknown>, ends: Partial<Relation> = {}) => onEdit([{ op: 'upsert_relation', relation: { ...relation, ...ends, props: { ...relation.props, ...patch } } }])
  const at = (e?: Entity): XY => (e?.geometry?.type === 'point' ? [e.geometry.x, e.geometry.y] : [0, 0])
  const points = [at(a), ...((relation.props.via as XY[]) ?? []), at(b)]
  const length = points.slice(1).reduce((s, p, i) => s + distance(points[i]!, p), 0)
  const forbidden = (relation.props.forbidden_profiles as string[] | undefined) ?? []
  return (
    <section aria-label="Свойства">
      <h3>Проход</h3>
      <p>{name(a)} — {name(b)}{metric && `, ${metres(length)}`}</p>
      <Field label="Движение">
        <select value={String(relation.props.direction ?? 'both')} onChange={(e) => set({ direction: e.target.value })}>
          <option value="both">В обе стороны</option>
          <option value="forward">Только от «{name(a)}» к «{name(b)}»</option>
        </select>
      </Field>
      {relation.props.direction === 'forward' && <button type="button" onClick={() => set({}, { source_id: relation.target_id, target_id: relation.source_id })}>Развернуть направление</button>}
      <Field label="Штраф, условных метров" hint="Прибавляется к длине при выборе маршрута">
        <NumberInput label="Штраф" value={num(relation.props.penalty) ?? 0} onCommit={(v) => set({ penalty: v ?? 0 })} />
      </Field>
      {profiles.map(([id, title]) => (
        <label key={id} className="check"><input type="checkbox" checked={forbidden.includes(id)} onChange={(e) => set({ forbidden_profiles: e.target.checked ? [...forbidden, id] : forbidden.filter((f) => f !== id) })} /> Запрещено: {title.toLowerCase()}</label>
      ))}
      <small className="mono">ID {relation.id}</small>
      <button type="button" className="danger" onClick={onRemove}>Удалить проход</button>
    </section>
  )
}
