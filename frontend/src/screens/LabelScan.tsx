import { useEffect, useRef, useState } from 'react'
import { useApp } from '../app-context'
import { api, download, errorText } from '../lib/api'
import type { ScanLabel, ScanResult, XY } from '../lib/types'
import { Dialog, ErrorNote, Note } from '../ui'

const FRAME_EVERY_MS = 400
const LONG_SIDE = 1800

/** Снимок телефона весит до 15 МБ. Для чтения и сравнения хватает меньшего, а поворот из EXIF применяется сразу. */
export async function shrink(file: File): Promise<File> {
  const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' }).catch(() => null)
  if (!bitmap) return file // непонятный файл объяснит сервер
  const scale = LONG_SIDE / Math.max(bitmap.width, bitmap.height)
  if (scale >= 1) return bitmap.close(), file
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(bitmap.width * scale)
  canvas.height = Math.round(bitmap.height * scale)
  const context = canvas.getContext('2d')!
  context.imageSmoothingQuality = 'high'
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  bitmap.close()
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', 0.92))
  return blob ? new File([blob], file.name.replace(/\.\w+$/, '.jpg'), { type: 'image/jpeg' }) : file
}

/** Что известно о прочитанной метке, словами. */
export function labelText({ match, format }: ScanLabel): string {
  switch (match.kind) {
    case 'cell': return `Ячейка ${match.address}`
    case 'instance': return `${match.product!.name}, экземпляр ${match.instance!.external_id ?? match.instance!.label}`
    case 'product': return `${match.product!.name}, ${match.product!.sku}`
    case 'conflict': return `Подходит нескольким предметам: ${match.candidates!.map((c) => c.product!.name).join('; ')}`
    default: return `Незнакомая метка ${format}`
  }
}

/** Кадры камеры отправляются только на сервер ObjectMap и не сохраняются, пока метка не прочитана. */
export function CameraScanner({ onFound, onClose }: { onFound: (frame: File, result: ScanResult) => void; onClose: () => void }) {
  const { space } = useApp()
  const video = useRef<HTMLVideoElement>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [frames, setFrames] = useState(0)
  const found = useRef(onFound)
  useEffect(() => {
    found.current = onFound
  })
  useEffect(() => {
    const controller = new AbortController()
    let stream: MediaStream | null = null
    let timer = 0
    const canvas = document.createElement('canvas')
    const look = async () => {
      const element = video.current
      if (controller.signal.aborted || !element) return
      if (element.videoWidth) {
        canvas.width = element.videoWidth
        canvas.height = element.videoHeight
        canvas.getContext('2d')!.drawImage(element, 0, 0)
        const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', 0.9))
        if (blob && !controller.signal.aborted) {
          const frame = new File([blob], 'камера.jpg', { type: 'image/jpeg' })
          try {
            const result = await api.upload<ScanResult>(`/spaces/${space.id}/scan`, frame, controller.signal)
            if (controller.signal.aborted) return
            setFrames((n) => n + 1)
            if (result.labels.length) return found.current(frame, result)
          } catch (e) {
            if (!controller.signal.aborted) setProblem(errorText(e))
            return
          }
        }
      }
      timer = window.setTimeout(() => void look(), FRAME_EVERY_MS)
    }
    const start = async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        return setProblem('Браузер даёт доступ к камере только на этом компьютере (localhost) или по HTTPS. Сфотографируйте метку и загрузите снимок.')
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1280 } }, audio: false })
      } catch (e) {
        const name = e instanceof DOMException ? e.name : ''
        return setProblem(name === 'NotAllowedError' ? 'Доступ к камере не разрешён. Загрузите фотографию метки.' : 'Камера не найдена или занята. Загрузите фотографию метки.')
      }
      if (controller.signal.aborted || !video.current) return stream.getTracks().forEach((t) => t.stop())
      video.current.srcObject = stream
      await video.current.play().catch(() => undefined)
      void look()
    }
    void start()
    return () => {
      controller.abort()
      clearTimeout(timer)
      stream?.getTracks().forEach((t) => t.stop())
    }
  }, [space.id])
  return (
    <div className="scanner">
      {problem ? <Note kind="warning">{problem}</Note> : (
        <>
          <video ref={video} muted playsInline aria-label="Изображение камеры" />
          <p className="muted" role="status">{frames ? 'Метка пока не читается. Поднесите её ближе и держите ровно.' : 'Наведите камеру на метку.'}</p>
        </>
      )}
      <button type="button" onClick={onClose}>Закрыть камеру</button>
    </div>
  )
}

/** Снимок с обведёнными метками и найденными предметами. */
export function ScanPreview({ url, result, chosen, outlines = [] }: { url: string; result: ScanResult | null; chosen: string | null; outlines?: XY[][] }) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)
  return (
    <div className="scan-preview">
      <img src={url} alt="Снимок" onLoad={(e) => setSize({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })} />
      {size && (
        <svg viewBox={`0 0 ${size.width} ${size.height}`} aria-hidden="true">
          {outlines.map((o, i) => <polygon key={`o${i}`} points={o.map((c) => c.join(',')).join(' ')} />)}
          {result?.labels.map((l, i) => <polygon key={i} points={l.corners.map((c) => c.join(',')).join(' ')} className={l.text === chosen ? 'is-chosen' : ''} />)}
        </svg>
      )}
    </div>
  )
}

/** QR-метка для печати. */
export function LabelDialog({ subject, id, title, detail, onClose }: { subject: 'cell' | 'product' | 'instance'; id: string; title: string; detail?: string; onClose: () => void }) {
  const { space } = useApp()
  const [image, setImage] = useState<{ url: string; blob: Blob } | null>(null)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    const controller = new AbortController()
    let url = ''
    api.blob(`/spaces/${space.id}/labels/${subject}/${id}`, controller.signal).then(
      (blob) => !controller.signal.aborted && setImage({ url: (url = URL.createObjectURL(blob)), blob }),
      (e) => !controller.signal.aborted && setError(e),
    )
    return () => (controller.abort(), URL.revokeObjectURL(url))
  }, [space.id, subject, id])
  return (
    <Dialog title="Метка для печати" onClose={onClose}>
      <ErrorNote error={error} />
      <figure className="label-sheet">
        {image && <img src={image.url} alt={`QR-метка: ${title}`} />}
        <figcaption><b>{title}</b>{detail && <span>{detail}</span>}</figcaption>
      </figure>
      <p className="muted">Печатайте со стороной не меньше 3 см. Метка действует в этой базе: после переноса пространства через JSON метки нужно напечатать заново.</p>
      <footer>
        <button type="button" disabled={!image} onClick={() => image && download(image.blob, `${title.replace(/[^\p{L}\p{N}]+/gu, '-')}.png`)}>Скачать PNG</button>
        <button type="button" className="primary" disabled={!image} onClick={() => window.print()}>Напечатать</button>
      </footer>
    </Dialog>
  )
}
