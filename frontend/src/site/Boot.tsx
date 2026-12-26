import { useEffect, useRef, useState, type ReactNode } from 'react'
import { AlreadyOpen, keepOffline, startEngine } from '../lib/engine'

/** Первый экран сайта: программа загружается в браузер один раз, дальше берётся из его памяти. */
export function Boot({ children }: { children: ReactNode }) {
  const [step, setStep] = useState({ text: 'Готовлю программу', share: 0.02 })
  const [state, setState] = useState<'loading' | 'ready' | 'busy' | 'failed'>('loading')
  const [reason, setReason] = useState('')
  const started = useRef(false)
  useEffect(() => {
    if (started.current) return
    started.current = true
    startEngine((text, share) => setStep({ text, share })).then(
      () => (setState('ready'), keepOffline()),
      (e: unknown) => {
        setState(e instanceof AlreadyOpen ? 'busy' : 'failed')
        setReason(e instanceof Error ? e.message : String(e))
      },
    )
  }, [])
  if (state === 'ready') return children
  return (
    <main className="login">
      <div className="boot">
        <img src="assets/icon.svg" alt="" width={64} height={64} />
        <h1>ObjectMap</h1>
        {state === 'loading' && (
          <>
            <progress value={step.share} max={1} aria-label="Загрузка" />
            <p role="status">{step.text}…</p>
            <p className="muted">Программа целиком работает в этой вкладке. Помещения и фотографии остаются в вашем браузере и никуда не отправляются.</p>
          </>
        )}
        {state === 'busy' && (
          <>
            <p role="alert">ObjectMap уже открыт в другой вкладке. Закройте её или продолжайте работу там.</p>
            <button type="button" className="primary big" onClick={() => location.reload()}>Проверить снова</button>
          </>
        )}
        {state === 'failed' && (
          <>
            <p role="alert">Не получилось запустить программу. Обновите страницу. Нужен браузер не старше двух лет: Chrome, Edge, Firefox или Safari.</p>
            <p className="muted mono">{reason}</p>
            <button type="button" className="primary big" onClick={() => location.reload()}>Попробовать снова</button>
          </>
        )}
      </div>
    </main>
  )
}
