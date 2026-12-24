import type { ReactNode } from 'react'
import { useApp } from '../app-context'
import { Icon } from '../icons'
import { metres, plural, spokenLine } from '../lib/format'
import type { Tour } from '../lib/types'
import { ErrorNote, Note } from '../ui'
import { Speak, Steps } from './Navigator'
import { Tile } from './Thumb'

interface Props {
  tour: Tour | null
  error: unknown
  loading: boolean
  onRetry: () => void
  /** Номер текущей остановки; равен числу остановок, когда всё собрано. */
  stop: number
  onStop: (n: number) => void
  asking: ReactNode
  floorId: string
  onFloor: (id: string, leg: number) => void
  onClose: () => void
  onFinish: () => void
}

/** Сбор по списку: порядок остановок и одна подсказка за раз. */
export function Picking({ tour, error, loading, onRetry, stop, onStop, asking, floorId, onFloor, onClose, onFinish }: Props) {
  const { profile, space } = useApp()
  const saved = tour && tour.total_distance_m !== null && tour.listed_distance_m !== null ? tour.listed_distance_m - tour.total_distance_m : 0
  const done = tour !== null && stop >= tour.stops.length
  return (
    <>
      <button type="button" className="link" onClick={onClose}><Icon name="back" />Изменить список</button>
      <h1>Сбор по списку</h1>
      {tour && (
        <div className="plaque" role="group" aria-label="Весь обход">
          <span className="where">{plural(tour.stops.length, 'остановка', 'остановки', 'остановок')}</span>
          <span className="cell">{saved >= 0.1 ? `на ${metres(saved)} короче, чем по порядку списка` : 'порядок уже самый удобный'}</span>
          <span className="far"><strong data-testid="tour-distance">{metres(tour.total_distance_m)}</strong><span>весь путь</span></span>
        </div>
      )}
      {asking}
      <ErrorNote error={error} onRetry={onRetry} />
      {loading && !tour && <p className="muted" role="status">Ищу самый короткий обход…</p>}
      {tour?.skipped.map((s) => <Note key={s.product.id} kind="warning">{s.product.name}: {s.reason === 'NO_ROUTE' ? 'сейчас туда не пройти' : 'подтверждённого места нет'}</Note>)}
      {tour && (
        <ol className="tour" aria-label="Остановки">
          {tour.stops.map((s, i) => {
            const now = i === stop
            const away = s.legs.find((l) => l.floor_id !== floorId)
            return (
              <li key={s.placement_id} className={now ? 'is-now' : i < stop ? 'is-done' : ''} aria-current={now ? 'step' : undefined}>
                <button type="button" onClick={() => onStop(i)}>
                  <span className="order">{i < stop ? <Icon name="check" size={18} /> : i + 1}</span>
                  {!now && <Tile id={s.product.image_id} />}
                  <span className="what"><b>{s.product.name}</b><br /><span className="muted">{spokenLine(s.address, profile.terms)}</span></span>
                </button>
                {now && (
                  <div className="inside">
                    <Steps steps={s.steps} />
                    {space.floors.length > 1 && away && (
                      <div className="legs">{s.legs.map((l, n) => <button key={n} type="button" aria-pressed={l.floor_id === floorId} onClick={() => onFloor(l.floor_id, n)}>{l.floor}</button>)}</div>
                    )}
                    <Speak steps={s.steps} />
                    <button type="button" className="primary big" onClick={() => onStop(i + 1)}><Icon name="check" />Взял</button>
                  </div>
                )}
              </li>
            )
          })}
        </ol>
      )}
      {done && (
        <>
          <Note kind="ok"><b>Всё собрано.</b> Количество на полках программа сама не меняет: если остаток изменился, запишите это в карточке предмета.</Note>
          <button type="button" className="primary big" onClick={onFinish}>Завершить</button>
        </>
      )}
      {tour && !tour.exact && <p className="muted">Предметов больше одиннадцати, поэтому порядок найден приближённо: он короткий, но не обязательно самый короткий.</p>}
      {tour?.warnings.includes('TRANSITION_LENGTH_UNKNOWN') && <p className="muted">Длина лестниц в расстояние не входит.</p>}
    </>
  )
}
