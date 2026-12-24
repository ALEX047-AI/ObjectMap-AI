import { useApp } from '../app-context'
import { api, useLoad } from '../lib/api'
import { metres, POSITION, when } from '../lib/format'
import type { RackCell, RackDetail } from '../lib/types'
import { ErrorNote } from '../ui'

interface Props {
  rackId: string
  target?: string | null
  onPick?: (cell: RackCell) => void
  revision?: number
}

/** Вид на фронт стеллажа: уровни снизу вверх, ячейки слева направо. Пропорции берутся из измеренных размеров. */
export function RackView({ rackId, target, onPick, revision = 0 }: Props) {
  const { map, profile } = useApp()
  const id = map!.version.id
  const detail = useLoad((s) => api.get<RackDetail>(`/maps/${id}/racks/${rackId}`, {}, s), [id, rackId, revision])
  if (detail.error) return <ErrorNote error={detail.error} onRetry={detail.reload} />
  if (!detail.data || detail.data.rack.id !== rackId) return <p className="loading">Загрузка…</p>
  const { rack, sections, contents_source, contents_as_of } = detail.data
  const width = rack.geometry?.type === 'box' ? rack.geometry.width : null
  const height = typeof rack.props.height_m === 'number' ? rack.props.height_m : null
  const size = (value: unknown) => ({ flexGrow: typeof value === 'number' ? value : 1 })
  return (
    <figure className="rack-view">
      <figcaption>
        <strong>{profile.terms.rack} {rack.code}</strong> {rack.name && <span>{rack.name}</span>}
        <small>{width && height ? `Вид спереди, ${metres(width)} × ${metres(height)}` : 'Размеры не измерены, показана схема'}</small>
        {contents_source === 'journal' && <small>Содержимое по журналу на {when(contents_as_of)}</small>}
      </figcaption>
      <div className="rack-front">
        {sections.map((section) => (
          <div key={section.id} className="rack-section" style={size(section.props.width_m)}>
            {[...section.levels].reverse().map((level) => (
              <div key={level.id} className="rack-level" style={size(level.props.height_m)}>
                <span className="rack-code">{sections.length > 1 && `${section.code} `}{level.code.replace(/^L(?=\d+$)/, 'полка ')}</span>
                {level.cells.map((cell) => (
                  <button
                    key={cell.id}
                    type="button"
                    style={size(cell.props.width_m)}
                    className={cell.id === target ? 'is-target' : cell.contents.length ? 'is-used' : ''}
                    aria-label={`${cell.address}: ${cell.contents.map((c) => `${c.name}, ${c.quantity}`).join('; ') || 'пусто'}${cell.id === target ? '. Здесь ваш предмет' : ''}`}
                    onClick={() => onPick?.(cell)}
                  >
                    <b>{cell.code.replace(/^C(?=\d+$)/, '')}</b>
                    {cell.contents.slice(0, 2).map((c) => (
                      <span key={c.id} title={c.name}>{c.name}{c.position && `, ${POSITION[c.position]}`}</span>
                    ))}
                    {cell.contents.length > 2 && <span>и ещё {cell.contents.length - 2}</span>}
                  </button>
                ))}
              </div>
            ))}
          </div>
        ))}
      </div>
    </figure>
  )
}
