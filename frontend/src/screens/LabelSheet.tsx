import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { useApp } from '../app-context'
import { api, useLoad } from '../lib/api'
import { plural, spokenLine } from '../lib/format'
import type { Found } from '../lib/types'
import { Dialog, ErrorNote, Segmented } from '../ui'

const LIMIT = 200
const AT_ONCE = 6
interface Subject { id: string; title: string; detail: string }

/** Лист A4 с метками полок или предметов. QR рисует сервер, раскладывает и печатает браузер. */
export function LabelSheet({ filters, onClose }: { filters: Record<string, string>; onClose: () => void }) {
  const { space, map, profile } = useApp()
  const [subject, setSubject] = useState<'cell' | 'product'>(map ? 'cell' : 'product')
  const racks = useMemo(() => [...new Set(Object.values(map?.addresses ?? {}).map((a) => a.rack))].sort((a, b) => a.localeCompare(b, 'ru', { numeric: true })), [map])
  const [rack, setRack] = useState(racks[0] ?? '')
  const products = useLoad((s) => api.get<Found>('/search', { space_id: space.id, ...filters, limit: LIMIT }, s), [space.id, filters])
  const [images, setImages] = useState<Record<string, string>>({})
  const [error, setError] = useState<unknown>(null)

  const list = useMemo<Subject[]>(() => {
    if (subject === 'product') return (products.data?.items ?? []).map((p) => ({ id: p.id, title: p.name, detail: p.sku }))
    return Object.entries(map?.addresses ?? {})
      .filter(([, a]) => a.rack === rack)
      .map(([id, a]) => ({ id, title: spokenLine(a, profile.terms), detail: a.text }))
      .sort((a, b) => a.detail.localeCompare(b.detail, 'ru', { numeric: true }))
      .slice(0, LIMIT)
  }, [subject, products.data, map, rack, profile.terms])

  useEffect(() => {
    const controller = new AbortController()
    const urls: string[] = []
    const queue = [...list]
    setImages({})
    setError(null)
    const work = async () => {
      for (let next = queue.shift(); next && !controller.signal.aborted; next = queue.shift()) {
        const { id } = next
        const url = URL.createObjectURL(await api.blob(`/spaces/${space.id}/labels/${subject}/${id}`, controller.signal))
        urls.push(url)
        if (!controller.signal.aborted) setImages((all) => ({ ...all, [id]: url }))
      }
    }
    void Promise.all(Array.from({ length: AT_ONCE }, work)).catch((e) => !controller.signal.aborted && setError(e))
    return () => (controller.abort(), urls.forEach((u) => URL.revokeObjectURL(u)))
  }, [list, subject, space.id])

  const ready = list.filter((s) => images[s.id]).length
  const sheet = list.map((s) => (
    <figure key={s.id}>
      {images[s.id] && <img src={images[s.id]} alt="" />}
      <figcaption><b>{s.title}</b><span>{s.detail}</span></figcaption>
    </figure>
  ))
  return (
    <Dialog title="Метки для печати" onClose={onClose} wide>
      <div className="row wrap">
        <Segmented label="Что печатать" value={subject} onChange={setSubject} options={[['cell', 'Места на полках'], ['product', 'Предметы']]} />
        {subject === 'cell' && racks.length > 0 && (
          <select aria-label={profile.terms.rack} value={rack} onChange={(e) => setRack(e.target.value)} style={{ width: 'auto' }}>
            {racks.map((r) => <option key={r} value={r}>{profile.terms.rack} {r}</option>)}
          </select>
        )}
      </div>
      <ErrorNote error={error ?? products.error} />
      {subject === 'product' && (products.data?.total ?? 0) > LIMIT && <p className="muted">Показаны первые {LIMIT} из {products.data!.total}. Сузьте список отбором.</p>}
      {list.length === 0 && <p>Печатать нечего: {subject === 'cell' ? 'на плане нет полок' : 'предметы не найдены'}.</p>}
      <div className="label-grid" data-testid="labels">{sheet}</div>
      <p className="muted">По три метки в ряд на листе A4. Наклейте метку места на полку: снимок такой метки сразу подставит место.</p>
      <footer>
        <button type="button" className="primary" disabled={!list.length || ready < list.length} onClick={() => window.print()}>
          {ready < list.length ? `Готовлю ${ready} из ${list.length}…` : `Напечатать ${plural(list.length, 'метку', 'метки', 'меток')}`}
        </button>
      </footer>
      {createPortal(<div className="label-grid print-only">{sheet}</div>, document.body)}
    </Dialog>
  )
}
