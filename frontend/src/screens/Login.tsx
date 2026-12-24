import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, session } from '../lib/api'
import { ErrorNote, Field } from '../ui'

/** Код из ссылки QR. Он сразу убирается из адреса, чтобы не остаться в истории браузера. */
function takeCode(): string {
  const code = /^#pair=([\w-]+)$/.exec(location.hash)?.[1] ?? ''
  if (code) history.replaceState(null, '', location.pathname)
  return code
}
const linked = takeCode()

export const hasLinkedCode = linked !== ''

/** Вход: телефон в своей сети вводит код с экрана компьютера, на общем сервере нужен токен администратора. */
export function Login({ onDone }: { onDone: () => void }) {
  const [mode, setMode] = useState<'code' | 'token' | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(linked !== '')
  const used = useRef(false)
  const done = useRef(onDone)
  useEffect(() => {
    done.current = onDone
  })

  useEffect(() => {
    api.get<{ auth: string }>('/health').then((h) => setMode(h.auth === 'code' ? 'code' : 'token'), setError)
    if (!linked || used.current) return
    used.current = true // код одноразовый, второй запрос его не примет
    api.pair(linked).then(() => done.current(), (e) => (setError(e), setBusy(false)))
  }, [])

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const value = String(new FormData(event.currentTarget).get('secret')).trim()
    setBusy(true)
    setError(null)
    try {
      if (mode === 'code') await api.pair(value)
      else {
        session.open(value)
        await api.get('/me')
      }
      onDone()
    } catch (e) {
      session.close()
      setError(e)
      setBusy(false)
    }
  }
  return (
    <main className="login">
      <form onSubmit={submit}>
        <img src="/assets/icon.svg" alt="" width={64} height={64} />
        <h1>ObjectMap</h1>
        {mode === 'token' ? (
          <Field label="Токен доступа" hint="Токен выдаёт администратор командой objectmap user-add">
            <input name="secret" type="password" autoComplete="off" required autoFocus />
          </Field>
        ) : (
          <Field label="Код с экрана компьютера" hint="На компьютере откройте ObjectMap и нажмите «Телефон»">
            <input name="secret" className="code-input" autoComplete="one-time-code" autoCapitalize="characters" autoCorrect="off" spellCheck={false} placeholder="ABCD-EFGH" maxLength={12} required />
          </Field>
        )}
        <ErrorNote error={error} />
        <button className="primary big" disabled={busy || !mode}>{busy ? 'Подключаюсь…' : mode === 'token' ? 'Войти' : 'Подключить'}</button>
      </form>
    </main>
  )
}
