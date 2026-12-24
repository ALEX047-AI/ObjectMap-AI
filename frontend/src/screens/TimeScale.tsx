import { useEffect, useRef, useState } from 'react'
import { when } from '../lib/format'

interface Mark {
  id: string
  at: string
  row: number
  title: string
}

const LEFT = 104
const ROW = 30

/** Шкала времени: события и наблюдения на общей оси. Подробности и доступность даёт таблица под шкалой. */
export function TimeScale({ marks, rows, selected, onSelect }: { marks: Mark[]; rows: string[]; selected: string | null; onSelect: (id: string) => void }) {
  const host = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry!.contentRect.width))
    observer.observe(host.current!)
    return () => observer.disconnect()
  }, [])
  const times = marks.map((m) => Date.parse(m.at))
  const [min, max] = [Math.min(...times), Math.max(...times)]
  const span = Math.max(max - min, 1000)
  const x = (t: number) => LEFT + 10 + ((t - min) / span) * Math.max(width - LEFT - 30, 1)
  const height = rows.length * ROW + 24
  return (
    <div className="timescale" ref={host}>
      {width > 0 && marks.length > 0 && (
        <svg width={width} height={height} role="img" aria-label={`Шкала времени с ${when(new Date(min).toISOString())} по ${when(new Date(max).toISOString())}`}>
          {rows.map((r, i) => (
            <g key={r}>
              <text x={0} y={i * ROW + 20}>{r}</text>
              <line x1={LEFT} x2={width} y1={i * ROW + 16} y2={i * ROW + 16} />
            </g>
          ))}
          {marks.map((m) => (
            <circle key={m.id} cx={x(Date.parse(m.at))} cy={m.row * ROW + 16} r={m.id === selected ? 7 : 5} className={`${m.row ? 'seen' : 'event'}${m.id === selected ? ' is-selected' : ''}`} onClick={() => onSelect(m.id)}>
              <title>{m.title}, {when(m.at)}</title>
            </circle>
          ))}
          <text x={LEFT} y={height - 4}>{when(new Date(min).toISOString())}</text>
          <text x={width} y={height - 4} textAnchor="end">{when(new Date(max).toISOString())}</text>
        </svg>
      )}
    </div>
  )
}
