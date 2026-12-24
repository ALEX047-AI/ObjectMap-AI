import { useCallback, useEffect, useState } from 'react'
import { Icon } from '../icons'
import { api } from '../lib/api'
import { when } from '../lib/format'
import type { PhoneState } from '../lib/types'
import { Dialog, ErrorNote, Note, Segmented } from '../ui'

const ROLE = { viewer: 'Только искать', operator: 'Искать и отмечать', admin: 'Ещё и менять план' } as const
type Role = keyof typeof ROLE
interface Invitation { code: string; url: string; expires_in_s: number }

const nice = (code: string) => `${code.slice(0, 4)}-${code.slice(4)}`

/** Подключение телефона: включить доступ, показать код, увидеть, что телефон вошёл. */
export function PhoneDialog({ onClose }: { onClose: () => void }) {
  const [state, setState] = useState<PhoneState | null>(null)
  const [role, setRole] = useState<Role>('operator')
  const [invitation, setInvitation] = useState<Invitation | null>(null)
  const [picture, setPicture] = useState<string | null>(null)
  const [known, setKnown] = useState<Set<string> | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const invite = useCallback(async (as: Role) => {
    const next = await api.post<Invitation>('/phone/invitations', { role: as })
    setInvitation(next)
    // Без библиотеки меток рисунка нет, но код и адрес можно ввести руками
    const image = await api.blob(`/phone/qr/${next.code}`).catch(() => null)
    setPicture(image && URL.createObjectURL(image))
  }, [])
  useEffect(() => () => void (picture && URL.revokeObjectURL(picture)), [picture])

  useEffect(() => {
    let alive = true
    const read = async () => {
      try {
        const next = await api.get<PhoneState>('/phone')
        if (!alive) return
        setState(next)
        setKnown((k) => k ?? new Set(next.devices.map((d) => d.id)))
      } catch (e) {
        if (alive) setError(e)
      }
    }
    void read()
    const timer = setInterval(() => void read(), 2000) // телефон входит сам, экран должен это заметить
    return () => ((alive = false), clearInterval(timer))
  }, [])

  const active = state?.active ?? false
  useEffect(() => {
    if (!active) return
    let alive = true
    const renew = () => void invite(role).catch((e) => alive && setError(e))
    renew()
    const timer = setInterval(renew, 9 * 60_000) // код живёт десять минут
    return () => ((alive = false), clearInterval(timer))
  }, [active, role, invite, state?.url])

  const act = async (work: () => Promise<PhoneState | null>) => {
    setBusy(true)
    setError(null)
    try {
      const next = await work()
      setState(next ?? (await api.get<PhoneState>('/phone')))
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }
  const fresh = state?.devices.filter((d) => known && !known.has(d.id)) ?? []
  return (
    <Dialog title="Телефон" onClose={onClose}>
      <ErrorNote error={error} />
      {state && !active && (
        <>
          <p>iPhone или телефон Android откроет ObjectMap прямо в браузере: поиск, путь, фото предмета. Ставить ничего не нужно.</p>
          <ul className="plain">
            <li>Телефон и этот компьютер должны быть в одной сети Wi-Fi.</li>
            <li>Windows спросит, разрешить ли доступ. Нажмите «Разрешить» для частной сети.</li>
            <li>Соединение не шифруется. Включайте дома или на работе, не в общественной сети.</li>
          </ul>
          <button type="button" className="primary big" disabled={busy} onClick={() => act(() => api.post<PhoneState>('/phone/enable'))}><Icon name="phone" />{busy ? 'Включаю…' : 'Включить доступ'}</button>
        </>
      )}
      {state?.moved && <Note kind="warning">Компьютер перешёл в другую сеть. <button type="button" onClick={() => act(() => api.post<PhoneState>('/phone/enable'))}>Обновить адрес</button></Note>}
      {fresh.map((d) => <Note key={d.id} kind="ok">Подключён: {d.name}. Можно закрыть это окно.</Note>)}
      {active && invitation && (
        <>
          <Segmented label="Что можно с телефона" value={role} onChange={setRole} options={Object.entries(ROLE) as [Role, string][]} />
          <div className="pairing">
            {picture && <img src={picture} alt="QR-код для подключения телефона" />}
            <ol>
              <li>Наведите камеру телефона на код и откройте ссылку.</li>
              <li>Не открывается камерой? Наберите в браузере телефона <b className="mono">{state!.url.replace('http://', '')}</b> и введите код <b className="mono" data-testid="code">{nice(invitation.code)}</b></li>
            </ol>
          </div>
          <p className="muted">Код действует 10 минут и один раз. Для следующего телефона <button type="button" className="link" onClick={() => invite(role).catch(setError)}>создайте новый</button>.</p>
          <details className="more">
            <summary>Телефон не открывает страницу</summary>
            <ul className="plain">
              <li>Проверьте, что телефон в той же сети Wi-Fi. Гостевая сеть обычно не подходит.</li>
              <li>Windows могла запретить доступ. В параметрах Wi-Fi выберите для своей домашней сети тип «Частная».</li>
              {state!.addresses.length > 1 && (
                <li>
                  <label>У компьютера несколько адресов, попробуйте другой:{' '}
                    <select value={new URL(state!.url).hostname} disabled={busy} onChange={(e) => { const address = e.target.value; void act(() => api.post<PhoneState>('/phone/enable', { address })) }}>
                      {state!.addresses.map((a) => <option key={a}>{a}</option>)}
                    </select>
                  </label>
                </li>
              )}
            </ul>
          </details>
        </>
      )}
      {state && state.devices.length > 0 && (
        <section>
          <h3>Подключённые телефоны</h3>
          <ul className="links">
            {state.devices.map((d) => (
              <li key={d.id}>
                <span><b>{d.name}</b><br /><small className="muted">{ROLE[d.role]}{d.last_seen_at && `, был на связи ${when(d.last_seen_at)}`}</small></span>
                <button type="button" className="link" disabled={busy} onClick={() => act(async () => (await api.delete(`/phone/devices/${d.id}`), null))}>Отключить</button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {active && <footer><button type="button" disabled={busy} onClick={() => (setInvitation(null), act(() => api.post<PhoneState>('/phone/disable')))}>Закрыть доступ всем телефонам</button></footer>}
    </Dialog>
  )
}

/** Значок на экране «Домой». В iPhone он открывается без строки браузера, но входит отдельно, поэтому нужен свой код. */
export function HomeScreenDialog({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Значок на экран «Домой»" onClose={onClose}>
      <ol>
        <li>На iPhone в Safari нажмите «Поделиться», затем «На экран „Домой“».</li>
        <li>На Android в меню браузера выберите «Добавить на главный экран».</li>
        <li>Откройте новый значок. Если он попросит код, создайте его на компьютере кнопкой «Телефон».</li>
      </ol>
    </Dialog>
  )
}
