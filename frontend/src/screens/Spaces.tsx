import { useState, type FormEvent } from 'react'
import { Icon } from '../icons'
import { api, errorText, useLoad } from '../lib/api'
import type { MapDocument, Profile, Space } from '../lib/types'
import { MapCanvas } from '../map/MapCanvas'
import { Dialog, Empty, ErrorNote, Field, Note } from '../ui'

interface Props {
  spaces: Space[]
  profiles: Record<string, Profile>
  missing: boolean
  onOpen: (id: string) => void
  onChanged: () => void
}

const PREVIEW = { plan: false, zones: true, walls: true, obstacles: true, racks: true, paths: false, labels: false }

export function Spaces({ spaces, profiles, missing, onOpen, onChanged }: Props) {
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [warnings, setWarnings] = useState<string[]>([])

  const create = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    try {
      const space = await api.post<Space>('/spaces', Object.fromEntries(new FormData(event.currentTarget)))
      onChanged()
      onOpen(space.id)
    } catch (e) {
      setError(e)
    }
  }
  const restore = async (file: File | undefined) => {
    if (!file) return
    setError(null)
    try {
      const document: unknown = JSON.parse(await file.text())
      const result = await api.post<{ warnings: string[] }>('/spaces/import', { document })
      setWarnings(result.warnings)
      onChanged()
    } catch (e) {
      setError(e instanceof SyntaxError ? new Error('Файл не является JSON') : new Error(errorText(e)))
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Помещения</h1>
        <label className="button">
          <Icon name="up" />Загрузить из файла
          <input type="file" accept="application/json,.json" className="visually-hidden" onChange={(e) => (void restore(e.target.files?.[0]), (e.target.value = ''))} />
        </label>
        <button type="button" className="primary" onClick={() => setCreating(true)}><Icon name="plus" />Новое помещение</button>
      </div>
      <p className="muted">ObjectMap помнит, где лежит каждый предмет, и ведёт к нему по плану.</p>
      {missing && <Note kind="warning">Помещение из ссылки не найдено или недоступно.</Note>}
      {!creating && <ErrorNote error={error} />}
      {warnings.map((w) => <Note key={w} kind="warning">{w}</Note>)}
      {spaces.length === 0 ? (
        <Empty title="Начнём с помещения">
          <p>Назовите комнату, склад или мастерскую. План нарисуется по размерам, его можно поправить.</p>
          <button type="button" className="primary big" onClick={() => setCreating(true)}><Icon name="plus" />Новое помещение</button>
        </Empty>
      ) : (
        <div className="spaces">
          {spaces.map((s) => (
            <button key={s.id} type="button" className="space" onClick={() => onOpen(s.id)}>
              <PlanPreview space={s} />
              <span className="about">
                <b>{s.name}</b>
                <span className="muted">{profiles[s.profile]?.title ?? s.profile}{s.floors.length > 1 && `, этажей: ${s.floors.length}`}{s.is_demo && ', пример'}</span>
                {s.pending_observations > 0 && <span className="warn">Ждут проверки: {s.pending_observations}</span>}
              </span>
            </button>
          ))}
        </div>
      )}
      {creating && (
        <Dialog title="Новое помещение" onClose={() => (setCreating(false), setError(null))}>
          <form onSubmit={create}>
            <Field label="Название"><input name="name" required maxLength={200} autoFocus placeholder="Например: Кладовая" /></Field>
            <Field label="Что это" hint="От этого зависят слова и поля карточек">
              <select name="profile">{Object.entries(profiles).map(([id, p]) => <option key={id} value={id}>{p.title}</option>)}</select>
            </Field>
            <Field label="Описание" hint="Необязательно"><textarea name="description" maxLength={2000} /></Field>
            <ErrorNote error={error} />
            <footer><button className="primary">Создать</button></footer>
          </form>
        </Dialog>
      )}
    </div>
  )
}

/** Настоящий план этажа, а не картинка: по нему помещение узнаётся сразу. */
function PlanPreview({ space }: { space: Space }) {
  const id = space.floors.find((f) => f.active)?.active?.id ?? null
  const map = useLoad(async (s) => (id ? api.get<MapDocument>(`/maps/${id}`, {}, s) : null), [id])
  return (
    <span className="plan-preview" aria-hidden="true" inert>
      {map.data ? <MapCanvas doc={map.data} label="" calm layers={PREVIEW} /> : <span className="none"><Icon name="plan" size={34} />{id ? '' : 'Плана пока нет'}</span>}
    </span>
  )
}
