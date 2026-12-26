import { useEffect, useState } from 'react'
import { useApp } from '../app-context'
import { Icon } from '../icons'
import { api } from '../lib/api'
import { SITE } from '../lib/engine'
import type { Product, Recognition } from '../lib/types'
import { Dialog, ErrorNote, Note } from '../ui'
import { labelText, ScanPreview, shrink } from './LabelScan'
import { ItemRow } from './ProductSearch'

/** Снимок с телефона или файл. Атрибут capture открывает камеру телефона, на компьютере откроется выбор файла. */
export function PhotoButtons({ busy, onFile }: { busy: boolean; onFile: (file: File) => void }) {
  const input = (capture: boolean) => (
    <input type="file" accept="image/png,image/jpeg" className="visually-hidden" disabled={busy} aria-label={capture ? 'Сфотографировать' : 'Выбрать фото'}
      {...(capture ? { capture: 'environment' as const } : {})}
      onChange={(e) => {
        const file = e.target.files?.[0]
        e.target.value = ''
        if (file) onFile(file)
      }} />
  )
  return (
    <div className="shoot">
      <label className="button big primary"><Icon name="camera" />Сфотографировать{input(true)}</label>
      <label className="button big"><Icon name="file" />Выбрать фото{input(false)}</label>
    </div>
  )
}

/** Чем закончилось сравнение, словами. */
export function lookText({ look, labels }: Recognition): string | null {
  if (look.status === 'recognised') return 'Похоже, это он. Проверьте:'
  if (look.status === 'choose') return 'Точно сказать нельзя. Выберите сами:'
  if (labels?.labels.length) return null
  if (look.status === 'no_photos') return 'В карточках пока нет фотографий, сравнивать не с чем. Добавьте фото предмета, и он будет узнаваться.'
  if (look.status === 'unavailable') return `Узнавание по виду ${SITE ? 'не загрузилось, обновите страницу' : 'на этом компьютере не установлено'}. Пока читаются только метки.`
  return 'Не узнаю предмет. Снимите ближе и ровнее, чтобы были видны рисунок или надписи. Гладкие одноцветные вещи по фото не узнаются.'
}

export function PhotoFind({ onClose, onChoose }: { onClose: () => void; onChoose: (p: Product) => void }) {
  const { space } = useApp()
  const [photo, setPhoto] = useState<string | null>(null)
  const [found, setFound] = useState<Recognition | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => () => void (photo && URL.revokeObjectURL(photo)), [photo])

  const look = async (file: File) => {
    setBusy(true)
    setError(null)
    setFound(null)
    try {
      const small = await shrink(file)
      setPhoto(URL.createObjectURL(small))
      setFound(await api.upload<Recognition>(`/spaces/${space.id}/recognise`, small))
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }
  const byLabel = [...new Map((found?.labels?.labels ?? []).filter((l) => l.match.product).map((l) => [l.match.product!.id, l])).values()]
  const other = (found?.labels?.labels ?? []).filter((l) => !l.match.product)
  const candidates = found?.look.candidates.filter((c) => !byLabel.some((l) => l.match.product!.id === c.product_id)) ?? []
  const text = found && lookText(found)
  return (
    <Dialog title="Найти по фото" onClose={onClose}>
      {!photo && <p>Снимите предмет или его метку. Программа прочитает QR или штрихкод, а без метки сравнит вид с фотографиями из карточек.</p>}
      {photo && <ScanPreview url={photo} result={found?.labels ?? null} outlines={found?.look.candidates.map((c) => c.outline)} chosen={null} />}
      {busy && <p className="muted" role="status">Сравниваю с карточками…</p>}
      <ErrorNote error={error} />
      {found && (
        <section className="scan-result" aria-label="Что на снимке">
          {byLabel.length > 0 && <p>Прочитана метка:</p>}
          <ul className="results">
            {byLabel.map((l) => (
              <li key={l.text}><button type="button" onClick={async () => onChoose(await api.get<Product>(`/products/${l.match.product!.id}`))}><Icon name="check" /><span>{labelText(l)}</span></button></li>
            ))}
          </ul>
          {other.map((l) => <Note key={l.text}>{labelText(l)}</Note>)}
          {text && (candidates.length || !byLabel.length) ? (found.look.candidates.length ? <p>{text}</p> : <Note kind="warning">{text}</Note>) : null}
          <ul className="results">
            {candidates.map((c) => <li key={c.product_id}><ItemRow product={c.product} note={`совпало деталей: ${c.agreeing}`} onClick={() => onChoose(c.product)} /></li>)}
          </ul>
        </section>
      )}
      <PhotoButtons busy={busy} onFile={(f) => void look(f)} />
      <p className="muted">Снимок обрабатывается {SITE ? 'в этой вкладке браузера' : 'самой программой'}, никуда не отправляется и не сохраняется.</p>
    </Dialog>
  )
}
