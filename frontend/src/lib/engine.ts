import type { Answer, Cancel, FromWorker, Question, Setup } from '../site/worker'

/** Сайт без сервера: вместо сети запросы принимает программа, запущенная в этой же вкладке. */
export const SITE = import.meta.env.MODE === 'site'

/** Имя базы IndexedDB совпадает с папкой данных внутри программы. */
export const DATABASE = '/objectmap'

type Listener = (step: string, share: number) => void
let worker: Worker | null = null
let next = 0
const waiting = new Map<number, { resolve: (r: Answer) => void; reject: (e: Error) => void }>()

export class AlreadyOpen extends Error {}

/** Одна вкладка на одну базу: две копии программы переписали бы данные друг друга. */
function alone(): Promise<boolean> {
  if (!navigator.locks) return Promise.resolve(true)
  return new Promise((resolve) => {
    void navigator.locks.request('objectmap', { ifAvailable: true }, (lock) => {
      resolve(lock !== null)
      return lock ? new Promise(() => undefined) : undefined // держим до закрытия вкладки
    })
  })
}

/** Второй раз сайт открывается без интернета: его файлы хранит браузер. */
export function keepOffline() {
  if ('serviceWorker' in navigator) void navigator.serviceWorker.register('sw.js').catch(() => undefined)
}

export async function startEngine(onProgress: Listener): Promise<void> {
  if (!(await alone())) throw new AlreadyOpen()
  await new Promise<void>((resolve, reject) => {
    worker = new Worker(new URL('../site/worker.ts', import.meta.url), { type: 'module' })
    worker.onerror = (e) => reject(new Error(e.message || 'Не удалось загрузить программу'))
    worker.onmessage = ({ data }: MessageEvent<FromWorker>) => {
      if (data.type === 'progress') onProgress(data.step, data.share)
      else if (data.type === 'ready') resolve()
      else if (data.type === 'failed') reject(new Error(data.message))
      else {
        const call = waiting.get(data.id)
        waiting.delete(data.id)
        if ('error' in data) call?.reject(new Error(data.error))
        else call?.resolve(data)
      }
    }
    const setup: Setup = { base: new URL(document.querySelector<HTMLMetaElement>('meta[name=engine]')!.content, document.baseURI).href, folder: DATABASE }
    worker.postMessage(setup)
  })
}

/** Тот же договор, что у fetch: адрес, заголовки, тело и Response в ответ. */
export async function ask(path: string, init: { method: string; headers: Record<string, string>; body?: string | FormData | Blob; signal?: AbortSignal }): Promise<Response> {
  const abort = () => new DOMException('Запрос отменён', 'AbortError')
  if (init.signal?.aborted) throw abort()
  const packed = new Request('http://localhost/', { method: 'POST', body: init.body ?? '' })
  const type = init.body instanceof FormData ? packed.headers.get('content-type')! : init.headers['Content-Type']
  const body = await packed.arrayBuffer()
  const [route = '', query = ''] = path.split('?')
  const id = next++
  const question: Question = { id, method: init.method, path: `/api/v1${route}`, query, headers: type ? [['content-type', type]] : [], body }
  const answer = await new Promise<Answer>((resolve, reject) => {
    waiting.set(id, { resolve, reject })
    init.signal?.addEventListener('abort', () => (waiting.delete(id), worker!.postMessage({ cancel: id } satisfies Cancel), reject(abort())), { once: true })
    worker!.postMessage(question, [body])
  })
  return new Response([204, 304].includes(answer.status) ? null : answer.body, { status: answer.status, headers: answer.headers })
}

/** Заменить всё в этом браузере содержимым копии, сделанной сайтом или программой. */
export async function bringBack(file: Blob): Promise<void> {
  const answer = await ask('/copy', { method: 'PUT', headers: {}, body: file })
  if (!answer.ok) throw new Error((await answer.json()).error.message)
  location.hash = ''
  location.reload()
}

/** Удалить всё, что сайт сохранил в этом браузере, и начать с примеров. */
export async function forget(): Promise<void> {
  worker?.terminate()
  await new Promise<void>((resolve, reject) => {
    const request = indexedDB.deleteDatabase(DATABASE)
    request.onsuccess = () => resolve()
    request.onerror = () => reject(new Error('Браузер не дал удалить данные'))
  })
  location.hash = ''
  location.reload()
}
