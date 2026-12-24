import type { Address, Kind, Profile } from './types'

const dateTime = new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })
export const when = (iso: string) => dateTime.format(new Date(iso))
export const metres = (value: number | null | undefined) =>
  value === null || value === undefined ? 'масштаб неизвестен' : `${value.toLocaleString('ru-RU', { maximumFractionDigits: 2 })}\u00a0м`

export const KIND: Record<Kind, string> = {
  zone: 'Зона',
  rack: 'Стеллаж',
  section: 'Секция',
  level: 'Уровень',
  cell: 'Ячейка',
  wall: 'Стена',
  obstacle: 'Препятствие',
  route_node: 'Точка пути',
  access_point: 'Подход',
}
export const EVENT: Record<string, string> = {
  placed: 'Размещён',
  moved: 'Перемещён',
  adjusted: 'Исправлено',
  removed: 'Списан с места',
  verified: 'Место подтверждено',
  map_published: 'Опубликована карта',
  observation_rejected: 'Наблюдение отклонено',
  passage_blocked: 'Проход закрыт',
  passage_opened: 'Проход открыт',
}
export const WARNING: Record<string, string> = {
  ACCESS_METHOD_NOT_VERIFIED: 'Способ доступа к уровню не подтверждён. Для верхних уровней обратитесь к ответственному сотруднику',
  SCALE_UNKNOWN: 'Карта не откалибрована: расстояние в метрах неизвестно',
  SCALE_NOT_VERIFIED: 'Масштаб карты не подтверждён измерением',
  GEOMETRY_NOT_VERIFIED: 'У части стеллажей нет габаритов: проходимость рядом с ними не проверена',
  CLEARANCE_UNKNOWN: 'Ширина человека или тележки для этой карты не задана: проверена только линия пути, протиснуться можно не везде',
  CLEARANCE_ASSUMED: 'Габариты движения приняты условно, на площадке их не измеряли',
  TRANSITION_LENGTH_UNKNOWN: 'Длина лестницы или подъём на лифте в расстояние не входят',
  ACCESS_FROM_BACK: 'Подход находится с задней стороны стеллажа',
  LOCATION_STALE: 'Место давно не подтверждалось',
  PENDING_OBSERVATION: 'Есть нерассмотренное наблюдение: предмет могли переставить',
}
export const SOURCE: Record<string, string> = {
  manual: 'вручную',
  photo: 'по фото',
  barcode: 'метка, введена вручную',
  label: 'метка на снимке',
  observation: 'по сообщению',
  legacy_import: 'импорт v0.4',
  csv_import: 'импорт CSV',
  demo: 'демонстрационные данные',
}
export const PLACE_SOURCE = {
  unknown: 'Место не указано',
  cell_label: 'Место прочитано с метки ячейки на том же снимке',
  manual: 'Место указал человек',
  manual_against_label: 'Место указал человек, метка ячейки на снимке другая',
}
export const OBSERVATION_STATUS = { pending: 'Ждёт проверки', confirmed: 'Подтверждено', rejected: 'Отклонено' }
export const POSITION = { left: 'слева', center: 'по центру', right: 'справа' }

export function plural(n: number, one: string, few: string, many: string) {
  const [d, h] = [n % 10, n % 100]
  return `${n.toLocaleString('ru-RU')} ${d === 1 && h !== 11 ? one : d >= 2 && d <= 4 && (h < 12 || h > 14) ? few : many}`
}

const NUMBERED: Record<string, string> = { section: 'S', level: 'L', cell: 'C' }
/** «L3» вслух — это «3». Обозначения, придуманные человеком, остаются как есть. */
const number = (part: string, code: string) => (code.startsWith(NUMBERED[part]!) && /^\d+$/.test(code.slice(1)) ? code.slice(1) : code)

/** Адрес так, как его произносят: крупно стеллаж, рядом полка и место. Полный код показывается отдельно. */
export function spoken(a: Address, terms: Profile['terms']): { rack: string; rest: string } {
  const section = a.section === 'S1' ? '' : `секция ${number('section', a.section)}, `
  return { rack: `${terms.rack} ${a.rack}`, rest: `${section}полка ${number('level', a.level)}, место ${number('cell', a.cell)}` }
}
export const spokenLine = (a: Address, terms: Profile['terms']) => Object.values(spoken(a, terms)).join(', ')
