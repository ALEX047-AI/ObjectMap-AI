import { useCallback, useEffect, useRef, useState } from 'react'
import { ask, SITE } from './engine'

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    readonly details: Record<string, unknown> = {},
    readonly requestId = '',
  ) {
    super(message)
  }
}

const TOKEN_KEY = 'objectmap.token'
/** Токен, введённый руками, живёт до закрытия вкладки. Подключённый по коду телефон помнит свой токен, пока его не отключат. */
export const session = {
  get token() {
    return sessionStorage.getItem(TOKEN_KEY) ?? localStorage.getItem(TOKEN_KEY)
  },
  open(token: string, keep = false) {
    session.close()
    ;(keep ? localStorage : sessionStorage).setItem(TOKEN_KEY, token)
  },
  close() {
    sessionStorage.removeItem(TOKEN_KEY)
    localStorage.removeItem(TOKEN_KEY)
  },
}

async function send(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  const headers: Record<string, string> = {}
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  const form = body instanceof FormData
  if (body !== undefined && !form) headers['Content-Type'] = 'application/json'
  let response: Response
  try {
    const init = { method, headers, signal, body: form ? body : body === undefined ? undefined : JSON.stringify(body) }
    response = SITE ? await ask(path, init) : await fetch(`/api/v1${path}`, init)
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError('OFFLINE', `${SITE ? 'Программа в этой вкладке не ответила' : 'Нет связи с сервером'}. Введённые данные сохранены на экране, повторите попытку`, 0)
  }
  if (response.ok) return response
  const payload = await response.json().catch(() => null)
  const e = payload?.error
  if (response.status === 401) window.dispatchEvent(new Event('objectmap:unauthorized'))
  const fields = (e?.details?.fields as { field: string; message: string }[] | undefined)?.map((f) => f.field).join(', ')
  throw new ApiError(e?.code ?? `HTTP_${response.status}`, (e?.message ?? 'Ошибка сервера') + (fields ? `: ${fields}` : ''), response.status, e?.details, e?.request_id)
}

const json = async <T>(r: Promise<Response>): Promise<T> => {
  const response = await r
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T)
}

export const api = {
  get: <T>(path: string, params?: Record<string, string | number | boolean | null | undefined>, signal?: AbortSignal) => {
    const query = new URLSearchParams()
    for (const [k, v] of Object.entries(params ?? {})) if (v !== undefined && v !== null && v !== '') query.set(k, String(v))
    return json<T>(send('GET', query.size ? `${path}?${query}` : path, undefined, signal))
  },
  post: <T>(path: string, body: unknown = {}, signal?: AbortSignal) => json<T>(send('POST', path, body, signal)),
  patch: <T>(path: string, body: unknown) => json<T>(send('PATCH', path, body)),
  /** Обмен кода с экрана компьютера на постоянный токен этого телефона. */
  pair: async (code: string) => {
    session.close()
    const { token, name } = await json<{ token: string; name: string }>(send('POST', '/phone/claim', { code, device: deviceName() }))
    session.open(token, true)
    return name
  },
  put: <T>(path: string, body: unknown) => json<T>(send('PUT', path, body)),
  delete: (path: string) => json<void>(send('DELETE', path)),
  upload: <T>(path: string, file: File, signal?: AbortSignal) => {
    const form = new FormData()
    form.append('file', file)
    return json<T>(send('POST', path, form, signal))
  },
  blob: async (path: string, signal?: AbortSignal) => (await send('GET', path, undefined, signal)).blob(),
}

export const errorText = (error: unknown) => (error instanceof Error ? error.message : 'Неизвестная ошибка')

export function deviceName(agent = navigator.userAgent, touch = navigator.maxTouchPoints): string {
  if (/iPhone/.test(agent)) return 'iPhone'
  // iPad по умолчанию представляется компьютером Mac, но у Mac нет сенсорного экрана
  if (/iPad/.test(agent) || (/Macintosh/.test(agent) && touch > 1)) return 'iPad'
  if (/Android/.test(agent)) return /Mobile/.test(agent) ? 'Телефон Android' : 'Планшет Android'
  return 'Другое устройство'
}

/** Загрузка с отменой: ответ на устаревший запрос никогда не заменит более новый. */
export function useLoad<T>(load: (signal: AbortSignal) => Promise<T>, deps: unknown[]) {
  const [state, setState] = useState<{ data: T | null; error: unknown; loading: boolean }>({ data: null, error: null, loading: true })
  const [tick, setTick] = useState(0)
  const latest = useRef(load)
  useEffect(() => {
    latest.current = load
  })
  const key = JSON.stringify(deps)
  useEffect(() => {
    const controller = new AbortController()
    setState((s) => ({ ...s, loading: true }))
    latest
      .current(controller.signal)
      .then((data) => !controller.signal.aborted && setState({ data, error: null, loading: false }))
      .catch((error) => !controller.signal.aborted && setState((s) => ({ data: s.data, error, loading: false })))
    return () => controller.abort()
  }, [key, tick])
  return { ...state, reload: useCallback(() => setTick((t) => t + 1), []) }
}

/** Изображение запрашивается с заголовком доступа, поэтому обычный src не подходит. */
export function useMedia(id: string | null | undefined): string | null {
  const [url, setUrl] = useState<string | null>(null)
  useEffect(() => {
    if (!id) return
    const controller = new AbortController()
    let created: string | null = null
    api
      .blob(`/media/${id}`, controller.signal)
      .then((blob) => {
        if (controller.signal.aborted) return
        created = URL.createObjectURL(blob)
        setUrl(created)
      })
      .catch(() => undefined)
    return () => {
      controller.abort()
      if (created) URL.revokeObjectURL(created)
      setUrl(null)
    }
  }, [id])
  return id ? url : null
}

export function download(blob: Blob, name: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000)
}

export function uuid(): string {
  // crypto.randomUUID есть только в защищённом контексте, а сервер могут открыть по адресу локальной сети.
  const b = crypto.getRandomValues(new Uint8Array(16))
  b[6] = (b[6]! & 0x0f) | 0x40
  b[8] = (b[8]! & 0x3f) | 0x80
  const h = [...b].map((x) => x.toString(16).padStart(2, '0')).join('')
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`
}
