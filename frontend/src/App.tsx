import { useCallback, useEffect, useMemo, useState } from 'react'
import { AppContext, type AppState, type Screen } from './app-context'
import { api, session, useLoad } from './lib/api'
import type { MapDocument, Profile, Space } from './lib/types'
import { Analytics } from './screens/Analytics'
import { Catalog } from './screens/Catalog'
import { hasLinkedCode, Login } from './screens/Login'
import { Memory } from './screens/Memory'
import { Navigator } from './screens/Navigator'
import { HomeScreenDialog, PhoneDialog } from './screens/Phone'
import { Settings } from './screens/Settings'
import { Spaces } from './screens/Spaces'
import { Studio } from './screens/Studio'
import { Icon, type IconName } from './icons'
import { SITE } from './lib/engine'
import { Dialog, ErrorNote, Segmented } from './ui'

const SCREENS: [Screen, string, IconName][] = [
  ['navigator', 'Найти', 'search'],
  ['catalog', 'Предметы', 'box'],
  ['studio', 'План', 'plan'],
  ['memory', 'История', 'clock'],
]
const MINOR: [Screen, string, IconName][] = [
  ['analytics', 'Обзор', 'chart'],
  ['settings', 'Настройки', 'gear'],
]

/** Адрес вида #/пространство/экран?floor=…: обновление страницы и «Назад» сохраняют место работы. */
function useHash() {
  const [hash, setHash] = useState(location.hash)
  useEffect(() => {
    const read = () => setHash(location.hash)
    window.addEventListener('hashchange', read)
    return () => window.removeEventListener('hashchange', read)
  }, [])
  return useMemo(() => {
    const [path = '', query = ''] = hash.replace(/^#\/?/, '').split('?')
    const [spaceId = '', screen = 'navigator'] = path.split('/')
    return { spaceId, screen: ([...SCREENS, ...MINOR].some(([id]) => id === screen) ? screen : 'navigator') as Screen, params: new URLSearchParams(query) }
  }, [hash])
}

function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem('objectmap.theme') ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'))
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('objectmap.theme', theme)
  }, [theme])
  return [theme, () => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))] as const
}

export function App() {
  const [theme, toggleTheme] = useTheme()
  const [locked, setLocked] = useState(hasLinkedCode)
  useEffect(() => {
    const lock = () => (session.close(), setLocked(true))
    window.addEventListener('objectmap:unauthorized', lock)
    return () => window.removeEventListener('objectmap:unauthorized', lock)
  }, [])
  if (locked) return <Login onDone={() => setLocked(false)} />
  return <Workspace theme={theme} toggleTheme={toggleTheme} />
}

function Workspace({ theme, toggleTheme }: { theme: string; toggleTheme: () => void }) {
  const { spaceId, screen, params } = useHash()
  const spaces = useLoad((s) => api.get<{ items: Space[] }>('/spaces', {}, s), [])
  const profiles = useLoad((s) => api.get<Record<string, Profile>>('/profiles', {}, s), [])
  const [message, setMessage] = useState('')
  const [more, setMore] = useState(false)
  const [extra, setExtra] = useState<'phone' | 'home' | null>(null)
  const health = useLoad((s) => api.get<{ auth: string }>('/health', {}, s), [])
  const hosting = health.data?.auth === 'local'
  const kiosk = params.get('kiosk') === '1'

  const space = spaces.data?.items.find((s) => s.id === spaceId)
  const floor = space?.floors.find((f) => f.id === params.get('floor')) ?? space?.floors[0]
  const activeId = floor?.active?.id ?? null
  const floorId = floor?.id
  const map = useLoad(async (s) => ({ floorId, doc: activeId ? await api.get<MapDocument>(`/maps/${activeId}`, {}, s) : null }), [floorId, activeId])

  useEffect(() => {
    if (!message) return
    const timer = setTimeout(() => setMessage(''), 6000)
    return () => clearTimeout(timer)
  }, [message])

  const go = useCallback(
    (next: Screen, extra: Record<string, string> = {}) => {
      const query = new URLSearchParams({ ...(floorId ? { floor: floorId } : {}), ...(kiosk ? { kiosk: '1' } : {}), ...extra })
      location.hash = `/${spaceId}/${next}?${query}`
    },
    [spaceId, floorId, kiosk],
  )
  const showFloor = useCallback(
    (id: string, extra: Record<string, string> = {}) => {
      const query = new URLSearchParams(location.hash.split('?')[1])
      for (const [key, value] of Object.entries({ leg: '', ...extra, floor: id })) {
        if (value) query.set(key, value)
        else query.delete(key)
      }
      location.hash = `/${spaceId}/${screen}?${query}`
    },
    [spaceId, screen],
  )
  const profile = space && profiles.data?.[space.profile]
  // Пока читается новая версия плана, остаётся прежняя: иначе экран закрылся бы вместе с начатым вводом
  const ready = map.data !== null && map.data.floorId === floorId
  const current = ready ? map.data!.doc : null
  const { reload } = spaces
  const state = useMemo<AppState | null>(
    () =>
      space && floor && profile
        ? { space, floor, profile, map: current, can: { operate: space.role !== 'viewer', edit: space.role === 'admin' }, refresh: reload, go, showFloor, params, notify: setMessage }
        : null,
    [space, floor, profile, current, reload, go, showFloor, params],
  )

  const open = (id: string) => (location.hash = `/${id}/navigator`)
  const body = () => {
    if (!state) {
      if (spaces.error || profiles.error) return <ErrorNote error={spaces.error ?? profiles.error} onRetry={() => (spaces.reload(), profiles.reload())} />
      if (!spaces.data || !profiles.data) return <p className="loading">Загрузка…</p>
      return <Spaces spaces={spaces.data.items} profiles={profiles.data} missing={spaceId !== ''} onOpen={open} onChanged={spaces.reload} />
    }
    if (map.error && !ready) return <ErrorNote error={map.error} onRetry={map.reload} />
    if (activeId && !ready) return <p className="loading">Загрузка карты…</p>
    const View = { navigator: Navigator, studio: Studio, catalog: Catalog, memory: Memory, analytics: Analytics, settings: Settings }[screen]
    return <View key={`${state.space.id}:${state.floor.id}`} />
  }

  const tab = ([id, title, icon]: [Screen, string, IconName], className = '') => (
    <button key={id} type="button" className={className} aria-current={screen === id ? 'page' : undefined} onClick={() => (setMore(false), go(id))}>
      <Icon name={icon} />{title}
      {id === 'memory' && space!.pending_observations > 0 && <span className="badge" title="Ждут проверки">{space!.pending_observations}</span>}
    </button>
  )
  const dark = theme === 'dark'
  const themeTitle = dark ? 'Светлая тема' : 'Тёмная тема'
  return (
    <AppContext value={state}>
      <div className={`app${kiosk ? ' is-kiosk' : ''}`}>
        {!kiosk && (state || spaces.data) && (
          <nav className="rail" aria-label="Разделы">
            <a href="#/" className="brand" aria-label="ObjectMap, все помещения"><img src="assets/icon.svg" alt="" width={44} height={44} /></a>
            {state && SCREENS.map((s) => tab(s))}
            {state && <button type="button" className="only-phone" aria-haspopup="dialog" onClick={() => setMore(true)}><Icon name="more" />Ещё</button>}
            <span className="spacer" />
            {state && MINOR.map((s) => tab(s, 'minor only-desk'))}
            {hosting && <button type="button" className={`minor${state ? ' only-desk' : ''}`} aria-haspopup="dialog" onClick={() => setExtra('phone')}><Icon name="phone" />Телефон</button>}
            <button type="button" className="minor only-desk" onClick={toggleTheme} aria-label={themeTitle}><Icon name={dark ? 'sun' : 'moon'} />{dark ? 'Светлая' : 'Тёмная'}</button>
          </nav>
        )}
        <div className="main">
          {state && (
            <header className="topbar">
              {!kiosk && (
                <select aria-label="Помещение" value={state.space.id} onChange={(e) => (e.target.value ? open(e.target.value) : (location.hash = '/'))}>
                  {spaces.data!.items.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  <option value="">Все помещения…</option>
                </select>
              )}
              {kiosk && <h2>{state.space.name}</h2>}
              {state.space.floors.length > 1 && (
                <Segmented label="Этаж" value={state.floor.id} onChange={showFloor} options={state.space.floors.map((f) => [f.id, f.name || f.code] as const)} />
              )}
              <span className="spacer" />
              {state.space.is_demo && <span className="tag">Демонстрационные данные</span>}
              {screen === 'navigator' && (
                <button type="button" className="quiet only-desk" onClick={() => go('navigator', { kiosk: kiosk ? '0' : '1' })} title="Крупный экран для планшета у входа"><Icon name="screen" />{kiosk ? 'Обычный вид' : 'Экран у входа'}</button>
              )}
            </header>
          )}
          <main className="content">{body()}</main>
        </div>
        {more && (
          <Dialog title="Ещё" onClose={() => setMore(false)}>
            <div className="menu">
              {MINOR.map((s) => tab(s))}
              <button type="button" onClick={() => (setMore(false), (location.hash = '/'))}><Icon name="home" />Все помещения</button>
              {hosting
                ? <button type="button" onClick={() => (setMore(false), setExtra('phone'))}><Icon name="phone" />Телефон</button>
                : !SITE && <button type="button" onClick={() => (setMore(false), setExtra('home'))}><Icon name="plus" />Значок на экран «Домой»</button>}
              <button type="button" onClick={toggleTheme}><Icon name={dark ? 'sun' : 'moon'} />{themeTitle}</button>
              <button type="button" onClick={() => (setMore(false), go('navigator', { kiosk: '1' }))}><Icon name="screen" />Экран у входа</button>
            </div>
          </Dialog>
        )}
        {extra === 'phone' && <PhoneDialog onClose={() => setExtra(null)} />}
        {extra === 'home' && <HomeScreenDialog onClose={() => setExtra(null)} />}
        <div className="toast" role="status" hidden={!message}>{message}</div>
      </div>
    </AppContext>
  )
}
