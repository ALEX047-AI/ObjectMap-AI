import type { Entity, MapDocument, Op, Relation } from './types'

/** Содержимое карты без служебных полей. Объекты неизменяемы: сравнение по ссылке достаточно для истории. */
export interface Content {
  entities: Map<string, Entity>
  relations: Map<string, Relation>
}

export const contentOf = (doc: MapDocument): Content => ({
  entities: new Map(doc.entities.map((e) => [e.id, e])),
  relations: new Map(doc.relations.map((r) => [r.id, r])),
})

const same = (a: unknown, b: unknown) => a === b || canonical(a) === canonical(b)
const canonical = (v: unknown): string =>
  JSON.stringify(v, (_, x) => (x && typeof x === 'object' && !Array.isArray(x) ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : 1))) : x))

/** Операции, превращающие сохранённое состояние в текущее. Сущности обновляются до удалений:
 *  иначе удаление зоны унесло бы с собой точку, которую из этой зоны уже вынесли. */
export function diff(base: Content, current: Content): Op[] {
  const ops: Op[] = []
  for (const entity of current.entities.values()) if (!same(base.entities.get(entity.id), entity)) ops.push({ op: 'upsert_entity', entity })
  for (const id of base.relations.keys()) if (!current.relations.has(id)) ops.push({ op: 'delete_relation', id })
  for (const id of base.entities.keys()) if (!current.entities.has(id)) ops.push({ op: 'delete_entity', id })
  for (const relation of current.relations.values()) if (!same(base.relations.get(relation.id), relation)) ops.push({ op: 'upsert_relation', relation })
  return ops
}

export function apply(content: Content, ops: Op[]): Content {
  const entities = new Map(content.entities)
  const relations = new Map(content.relations)
  for (const op of ops) {
    if (op.op === 'upsert_entity') entities.set(op.entity.id, op.entity)
    else if (op.op === 'upsert_relation') relations.set(op.relation.id, op.relation)
    else if (op.op === 'delete_relation') relations.delete(op.id)
    else {
      const doomed = new Set([op.id])
      for (let size = 0; size !== doomed.size; ) {
        size = doomed.size
        for (const e of entities.values()) if (e.parent_id && doomed.has(e.parent_id)) doomed.add(e.id)
      }
      for (const id of doomed) entities.delete(id)
      for (const r of relations.values()) if (doomed.has(r.source_id) || doomed.has(r.target_id)) relations.delete(r.id)
    }
  }
  return { entities, relations }
}

export interface History {
  base: Content
  past: Content[]
  now: Content
  future: Content[]
}
export type HistoryAction =
  | { type: 'reset'; content: Content; pending?: Op[] }
  | { type: 'edit'; ops: Op[]; merge?: boolean }
  | { type: 'saved'; content: Content }
  | { type: 'undo' }
  | { type: 'redo' }

const LIMIT = 200

export function history(state: History, action: HistoryAction): History {
  switch (action.type) {
    case 'reset':
      return { base: action.content, past: [], now: action.pending ? apply(action.content, action.pending) : action.content, future: [] }
    case 'edit':
      // merge объединяет шаги одного перетаскивания в одну запись истории.
      return { ...state, past: action.merge ? state.past : [...state.past, state.now].slice(-LIMIT), now: apply(state.now, action.ops), future: [] }
    case 'saved':
      return { ...state, base: action.content }
    case 'undo': {
      const previous = state.past.at(-1)
      return previous ? { ...state, past: state.past.slice(0, -1), now: previous, future: [state.now, ...state.future] } : state
    }
    case 'redo': {
      const [next, ...rest] = state.future
      return next ? { ...state, past: [...state.past, state.now], now: next, future: rest } : state
    }
  }
}

export function freeCode(content: Content, prefix: string, kinds: string[]): string {
  const used = new Set([...content.entities.values()].filter((e) => kinds.includes(e.kind)).map((e) => e.code.toLowerCase()))
  let n = 1
  while (used.has(`${prefix}${n}`.toLowerCase())) n++
  return `${prefix}${n}`
}
