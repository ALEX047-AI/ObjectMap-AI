import { loadPyodide, type PyodideAPI } from 'pyodide'
import type { PyProxy } from 'pyodide/ffi'
import { prepareZXingModule, ZXING_WASM_VERSION, type ZXingFullModule } from 'zxing-wasm/full'

export interface Question { id: number; method: string; path: string; query: string; headers: [string, string][]; body: ArrayBuffer }
export interface Answer { type: 'answer'; id: number; status: number; headers: [string, string][]; body: ArrayBuffer }
export interface Cancel { cancel: number }
export interface Setup { base: string; folder: string }
export type FromWorker =
  | { type: 'progress'; step: string; share: number }
  | { type: 'ready' }
  | { type: 'failed'; message: string }
  | Answer
  | { type: 'error'; id: number; error: string }


interface Engine {
  start(): Promise<void>
  settle(): void
  bring_back(archive: unknown): Promise<string>
  use_labels(read: unknown, write: unknown, version: string): void
  use_vision(): void
  request(method: string, path: string, query: string, headers: unknown, body: unknown): Promise<PyProxy>
}

const PACKAGES = '/packages'
const COPY = '/api/v1/copy' // возврат копии есть только на сайте: у программы это делает запуск с файлом
// Ответ этих запросов зависит от OpenCV, она догружается после первого экрана.
const needsVision = (q: Question) => /\/(capabilities|recognise)$/.test(q.path) || (q.method === 'POST' && /\/observations$/.test(q.path))
const post = (message: FromWorker, transfer: Transferable[] = []) => self.postMessage(message, { transfer })

async function load(url: string): Promise<ArrayBuffer> {
  const response = await fetch(url)
  if (!response.ok) throw new Error(`Файл сайта не загрузился: ${url}, ответ ${response.status}`)
  return response.arrayBuffer()
}

function reader(zxing: ZXingFullModule) {
  return (pixels: PyProxy, width: number, height: number, formats: string, returnErrors: boolean) => {
    const view = pixels as unknown as { getBuffer(): { data: Uint8Array; release(): void } }
    const buffer = view.getBuffer()
    const at = zxing._malloc(width * height)
    try {
      zxing.HEAPU8.set(buffer.data, at)
      const found = zxing.readBarcodesFromPixmap(at, width, height, {
        formats, returnErrors, tryHarder: true, tryRotate: true, tryInvert: true, tryDownscale: true, tryDenoise: false, binarizer: 0, isPure: false,
        downscaleFactor: 3, downscaleThreshold: 500, minLineCount: 2, maxNumberOfSymbols: 255, validateOptionalChecksum: false, eanAddOnSymbol: 0,
        textMode: 0, characterSet: 0, tryCode39ExtendedMode: true,
      })
      try {
        return python.toPy(Array.from({ length: found.size() }, (_, i) => {
          const b = found.get(i)!
          const p = b.position
          const corners = [p.topLeft, p.topRight, p.bottomRight, p.bottomLeft].flatMap((q) => [q.x, q.y])
          return [b.text, b.format, b.isValid, corners]
        })) as PyProxy
      } finally {
        found.delete()
      }
    } finally {
      zxing._free(at)
      buffer.release()
    }
  }
}

function writer(zxing: ZXingFullModule) {
  return (text: string, level: string, scale: number) => {
    const { symbol, error } = zxing.writeBarcodeFromText(text, { format: 'QRCode', options: `ecLevel=${level}`, scale, rotate: 0, invert: false, addHRT: false, addQuietZones: true })
    if (error) throw new Error(error)
    const margin = 4 // тихая зона стандарта QR в клетках
    const side = (symbol.width + 2 * margin) * scale
    const pixels = new Uint8Array(side * side).fill(255)
    for (let y = 0; y < symbol.height * scale; y++) {
      for (let x = 0; x < symbol.width * scale; x++) {
        if (symbol.data[Math.floor(y / scale) * symbol.width + Math.floor(x / scale)] === 0) pixels[(y + margin * scale) * side + x + margin * scale] = 0
      }
    }
    return python.toPy([side, pixels]) as PyProxy
  }
}

let python: PyodideAPI
let engine: Engine
let vision: Promise<void> = Promise.resolve()
const cancelled = new Set<number>()

const sync = (fromStore: boolean) => new Promise<void>((resolve, reject) => python.FS.syncfs(fromStore, (e: unknown) => (e ? reject(e) : resolve())))

async function start({ base, folder }: Setup) {
  post({ type: 'progress', step: 'Загружаю программу', share: 0.1 })
  const wasm = `${base}zxing_full.wasm`
  const [api, core, zxing] = await Promise.all([
    loadPyodide({ indexURL: `${base}pyodide/`, env: { HOME: '/home', PYTHONDONTWRITEBYTECODE: '1' } }),
    load(`${base}core.zip`),
    prepareZXingModule({ overrides: { locateFile: () => wasm }, fireImmediately: true }),
  ])
  python = api
  post({ type: 'progress', step: 'Запускаю программу', share: 0.5 })
  python.unpackArchive(core, 'zip', { extractDir: PACKAGES })
  python.FS.mkdirTree(folder)
  const { IDBFS } = (python.FS as unknown as { filesystems: { IDBFS: Parameters<typeof python.FS.mount>[0] } }).filesystems
  python.FS.mount(IDBFS, {}, folder)
  await sync(true)
  engine = python.runPython(`import sys; sys.path.insert(0, ${JSON.stringify(PACKAGES)}); from objectmap.browser import BrowserApp; BrowserApp(${JSON.stringify(folder)})`)
  post({ type: 'progress', step: 'Открываю ваши помещения', share: 0.8 })
  await engine.start()
  const [read, write] = [reader(zxing), writer(zxing)]
  engine.use_labels(read, write, `zxing-cpp, сборка zxing-wasm ${ZXING_WASM_VERSION}`)
  await save()
  post({ type: 'ready' })
  vision = load(`${base}vision.zip`).then((archive) => {
    python.unpackArchive(archive, 'zip', { extractDir: PACKAGES })
    engine.use_vision()
  }).catch((e: unknown) => console.error('OpenCV не загрузилась', e)) // раздел честно ответит, что узнавания нет
}

async function save(settle = true) {
  if (settle) engine.settle()
  await sync(false)
}

/** Отказ в том же виде, в котором его присылает программа. */
function refuse(id: number, status: number, code: string, message: string) {
  const body = new TextEncoder().encode(JSON.stringify({ error: { code, message, request_id: '' } })).buffer
  post({ type: 'answer', id, status, headers: [['content-type', 'application/json']], body })
}

async function serve(q: Question) {
  if (needsVision(q)) await vision
  if (cancelled.delete(q.id)) return
  if (q.path === COPY) {
    const problem = await engine.bring_back(python.toPy(new Uint8Array(q.body)))
    if (problem) return refuse(q.id, 422, 'BACKUP', problem)
    await save(false)
    return post({ type: 'answer', id: q.id, status: 204, headers: [], body: new ArrayBuffer(0) })
  }
  const result = await engine.request(q.method, q.path, q.query, python.toPy(q.headers), python.toPy(new Uint8Array(q.body)))
  const [status, headers, body] = result.toJs() as [number, [string, string][], Uint8Array]
  result.destroy()
  if (q.method !== 'GET' && status < 400) {
    try {
      await save()
    } catch {
      return refuse(q.id, 507, 'STORAGE', 'Браузер не сохранил изменения. Освободите место или откройте сайт не в частном окне')
    }
  }
  const own = body.slice().buffer
  post({ type: 'answer', id: q.id, status, headers, body: own }, [own])
}

// Запросы идут строго по одному: у программы в браузере один поток и одна база.
let queue: Promise<void> = Promise.resolve()
self.onmessage = ({ data }: MessageEvent<Setup | Question | Cancel>) => {
  if ('cancel' in data) cancelled.add(data.cancel)
  else if ('base' in data) queue = start(data).catch((e: unknown) => post({ type: 'failed', message: String(e instanceof Error ? e.message : e) }))
  else queue = queue.then(() => serve(data)).catch((e: unknown) => {
    console.error(e)
    post({ type: 'error', id: data.id, error: String(e) })
  })
}
