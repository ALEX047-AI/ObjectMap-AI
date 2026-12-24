import { useEffect, useState, type FormEvent } from 'react'
import { useApp } from '../app-context'
import { api, ApiError } from '../lib/api'
import type { Observation, Product, Recognition, ScanLabel, ScanResult } from '../lib/types'
import { Dialog, ErrorNote, Field, Note, Segmented } from '../ui'
import { CameraScanner, labelText, ScanPreview, shrink } from './LabelScan'
import { lookText, PhotoButtons } from './PhotoFind'
import { CellSelect, ItemRow, ProductPicker } from './ProductSearch'

const isSubject = (l: ScanLabel) => l.match.kind !== 'cell'

export function ObservationForm({ product, cellId, onClose, onSaved }: { product?: Product; cellId?: string; onClose: () => void; onSaved: (o: Observation) => void }) {
  const { space } = useApp()
  const [subject, setSubject] = useState<Product | null>(product ?? null)
  const [kind, setKind] = useState<'seen' | 'not_seen'>('seen')
  const [cell, setCell] = useState(cellId ?? '')
  const [tag, setTag] = useState('')
  const [note, setNote] = useState('')
  const [photo, setPhoto] = useState<{ file: File; url: string } | null>(null)
  const [scan, setScan] = useState<ScanResult | null>(null)
  const [label, setLabel] = useState<string | null>(null)
  const [look, setLook] = useState<Recognition | null>(null)
  const [byLook, setByLook] = useState(false)
  const [camera, setCamera] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const photoUrl = photo?.url
  useEffect(() => () => void (photoUrl && URL.revokeObjectURL(photoUrl)), [photoUrl])

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await work()
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }
  const choose = async (l: ScanLabel) => {
    setLabel(l.text)
    if (l.match.product) setSubject(await api.get<Product>(`/products/${l.match.product.id}`))
  }
  const adopt = async (file: File, result: ScanResult) => {
    setPhoto({ file, url: URL.createObjectURL(file) })
    setScan(result)
    setLabel(null)
    const cells = [...new Set(result.labels.filter((l) => !isSubject(l)).map((l) => l.match.cell_id!))]
    if (cells.length === 1) setCell(cells[0]!)
    // Единственная метка предмета выбирается сразу, из нескольких выбирает человек.
    const subjects = result.labels.filter(isSubject)
    if (new Set(subjects.map((l) => l.text)).size === 1) await choose(subjects[0]!)
  }
  const examine = (original: File) =>
    run(async () => {
      const file = await shrink(original)
      setPhoto({ file, url: URL.createObjectURL(file) })
      setScan(null)
      setLabel(null)
      setLook(null)
      setByLook(false)
      try {
        const seen = await api.upload<Recognition>(`/spaces/${space.id}/recognise`, file)
        setLook(seen)
        if (seen.labels) await adopt(file, seen.labels)
      } catch (e) {
        if (e instanceof ApiError && e.status === 422) setPhoto(null) // файл не годится и как свидетельство
        throw e
      }
    })
  const pick = (p: Product | null) => {
    setSubject(p)
    // Человек указал другой предмет: снимок остаётся свидетельством, но не как прочитанная метка этого предмета.
    const match = scan?.labels.find((l) => l.text === label)?.match
    if (match?.product && p && p.id !== match.product.id) setLabel(null)
    setByLook(false)
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void run(async () => {
      const media = photo && (await api.upload<{ id: string }>(`/spaces/${space.id}/media`, photo.file)).id
      onSaved(
        await api.post<Observation>('/observations', {
          space_id: space.id, product_id: subject?.id ?? null, external_id: tag || null, kind, cell_id: cell || null, note, media_id: media,
          label_text: label, by_look: byLook && !label, source: tag ? 'barcode' : media ? 'photo' : 'manual',
        }),
      )
    })
  }
  const subjects = [...new Map(scan?.labels.filter(isSubject).map((l) => [l.text, l])).values()]
  const cells = scan?.labels.filter((l) => !isSubject(l)) ?? []
  const current = subjects.find((l) => l.text === label)
  return (
    <Dialog title="Где предмет на самом деле?" onClose={onClose}>
      <form onSubmit={submit}>
        <Segmented value={kind} onChange={setKind} label="Что произошло" options={[['seen', 'Нашёл предмет'], ['not_seen', 'Его нет на месте']]} />
        {!photo && (
          <>
            <PhotoButtons busy={busy} onFile={(f) => void examine(f)} />
            <button type="button" className="quiet" hidden={camera} onClick={() => setCamera(true)}>Прочитать метку живой камерой</button>
          </>
        )}
        {busy && photo && !scan && <p className="muted" role="status">Смотрю, что на снимке…</p>}
        {camera && <CameraScanner onClose={() => setCamera(false)} onFound={(file, result) => (setCamera(false), void run(() => adopt(file, result)))} />}
        {photo && <ScanPreview url={photo.url} result={scan} outlines={look?.look.candidates.map((c) => c.outline)} chosen={label} />}
        {photo && <button type="button" className="quiet" onClick={() => (setPhoto(null), setScan(null), setLook(null), setLabel(null), setByLook(false))}>Убрать снимок</button>}
        {scan && (
          <section className="scan-result" aria-label="Прочитанные метки">
            {scan.labels.length === 0 && !look?.look.candidates.length && (
              <Note kind="warning">{scan.unreadable ? 'Метка видна, но не читается: повреждена, размыта или слишком мелкая.' : 'Меток на снимке не найдено.'} {look ? lookText(look) : 'Выберите предмет вручную.'} Это не значит, что предмета нет.</Note>
            )}
            {subjects.length === 0 && look && look.look.candidates.length > 0 && (
              <>
                <p>{lookText(look)}</p>
                <ul className="results">
                  {look.look.candidates.map((c) => (
                    <li key={c.product_id}><ItemRow product={c.product} pressed={byLook && subject?.id === c.product_id} note={`совпало деталей: ${c.agreeing}`} onClick={() => (setSubject(c.product), setByLook(true))} /></li>
                  ))}
                </ul>
              </>
            )}
            {subjects.length > 1 && <p>На снимке несколько меток. Выберите ту, о которой наблюдение:</p>}
            <ul>
              {subjects.map((l) => (
                <li key={l.text}>
                  <label className="check">
                    {subjects.length > 1 && <input type="radio" name="scan" checked={label === l.text} onChange={() => void run(() => choose(l))} />}
                    <span><b>{labelText(l)}</b><small className="mono">{l.format}: {l.text}</small></span>
                  </label>
                </li>
              ))}
              {cells.map((l) => <li key={l.text}><b>{labelText(l)}</b><small>Место предложено меткой ячейки, его можно изменить</small></li>)}
            </ul>
            {current && !current.match.product && <Note kind="warning">Система не знает, что это за метка. Выберите предмет ниже, метка сохранится как свидетельство.</Note>}
          </section>
        )}
        <div className="field"><span>Предмет</span><ProductPicker value={subject} onChange={pick} /></div>
        <Field label={kind === 'seen' ? 'Где лежит' : 'Какое место проверили'}>
          <CellSelect value={cell} onChange={setCell} required={kind === 'not_seen'} empty="Место неизвестно" />
        </Field>
        <details className="more">
          <summary>Дополнительно</summary>
          {!label && (
            <Field label="Метка экземпляра" hint="Ручной сканер штрихкода вводит её как клавиатура">
              <input value={tag} onChange={(e) => setTag(e.target.value)} maxLength={120} autoComplete="off" />
            </Field>
          )}
          <Field label="Примечание"><textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} /></Field>
        </details>
        <p className="muted">Место в памяти изменится, когда запись проверят в разделе «История».</p>
        <ErrorNote error={error} />
        <footer><button className="primary" disabled={busy || (!subject && !tag)}>Отправить на проверку</button></footer>
      </form>
    </Dialog>
  )
}
