import { useState, type FormEvent } from 'react'
import { useApp } from '../app-context'
import { api, download, useLoad } from '../lib/api'
import { bringBack, forget, SITE } from '../lib/engine'
import { when } from '../lib/format'
import type { Capability, Profile } from '../lib/types'
import { ErrorNote, Field, Note } from '../ui'

const STATUS = { available: 'Работает', partial: 'Частично', not_implemented: 'Не реализовано' }

export function Settings() {
  const { space, can, refresh, notify } = useApp()
  const [error, setError] = useState<unknown>(null)
  const capabilities = useLoad((s) => api.get<{ items: Capability[] }>('/capabilities', {}, s), [])
  const profiles = useLoad((s) => api.get<Record<string, Profile>>('/profiles', {}, s), [])
  const health = useLoad((s) => api.get<{ version: string; auth: string }>('/health', {}, s), [])
  const integrity = useLoad((s) => api.get<{ ok: boolean; problems: string[]; events: number; open_placements: number }>(`/spaces/${space.id}/integrity`, {}, s), [space.id])
  const audit = useLoad(async (s) => (can.edit ? api.get<{ items: { actor: string; action: string; target: string; at: string }[] }>(`/spaces/${space.id}/audit`, { limit: 20 }, s) : null), [space.id, can.edit])

  const attempt = async (work: () => Promise<void>) => {
    setError(null)
    try {
      await work()
    } catch (e) {
      setError(e)
    }
  }
  const save = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const body = Object.fromEntries(new FormData(event.currentTarget))
    void attempt(async () => (await api.patch(`/spaces/${space.id}`, body), refresh(), notify('Настройки сохранены')))
  }
  const addFloor = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = event.currentTarget
    const body = Object.fromEntries(new FormData(form))
    void attempt(async () => (await api.post(`/spaces/${space.id}/floors`, body), form.reset(), refresh(), notify('Этаж добавлен')))
  }

  return (
    <div className="page">
      <div className="page-head"><h1>Настройки</h1></div>
      <ErrorNote error={error} />
      <div className="columns">
        <form onSubmit={save} className="box">
          <h2>Помещение</h2>
          <fieldset disabled={!can.edit}>
            <Field label="Название"><input name="name" defaultValue={space.name} required /></Field>
            <Field label="Что это"><select name="profile" defaultValue={space.profile} key={String(!!profiles.data)}>{Object.entries(profiles.data ?? {}).map(([id, p]) => <option key={id} value={id}>{p.title}</option>)}</select></Field>
            <Field label="Описание"><textarea name="description" defaultValue={space.description} /></Field>
            <button className="primary">Сохранить</button>
          </fieldset>
        </form>
        <form onSubmit={addFloor} className="box">
          <h2>Этажи</h2>
          <ul>{space.floors.map((f) => <li key={f.id}>{f.name || f.code}{f.active ? `, карта версии ${f.active.number}` : ', без карты'}</li>)}</ul>
          <fieldset disabled={!can.edit}>
            <Field label="Код"><input name="code" required maxLength={60} /></Field>
            <Field label="Название"><input name="name" maxLength={200} /></Field>
            <button>Добавить этаж</button>
          </fieldset>
        </form>
        <section className="box">
          <h2>Данные</h2>
          <button type="button" onClick={() => attempt(async () => download(await api.blob(`/spaces/${space.id}/export`), 'objectmap-space.json'))}>Скачать всё одним файлом</button>
          <p className="muted">Одно помещение: план, каталог, наблюдения и история, без изображений.</p>
          {health.data && health.data.auth !== 'token' && health.data.auth !== 'code' && (
            <>
              <button type="button" onClick={() => attempt(async () => (download(await api.blob('/backup'), 'objectmap-copy.zip'), notify('Копия сохранена')))}>Скачать копию всех помещений</button>
              {SITE
                ? <p className="muted">Вся база вместе с фотографиями. Сайт хранит данные только в этом браузере: если очистить его данные, вернуть их поможет копия.</p>
                : <p className="muted">Вся база вместе с фотографиями. Каждый день программа сама сохраняет такую копию в папку backups рядом с базой и хранит семь последних.</p>}
            </>
          )}
          {SITE && (
            <details className="more">
              <summary>Вернуть копию</summary>
              <p>Помещения, фотографии и история в этом браузере заменятся содержимым копии. Подойдёт и копия из программы для Windows.</p>
              <label>Файл копии<input type="file" accept=".zip,application/zip" onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void attempt(() => bringBack(file)) }} /></label>
            </details>
          )}
          {SITE && (
            <details className="more">
              <summary>Начать заново</summary>
              <p>Помещения, фотографии и история в этом браузере удалятся без возможности вернуть. Останутся примеры.</p>
              <button type="button" className="danger" onClick={() => attempt(forget)}>Удалить мои данные из браузера</button>
            </details>
          )}
          <h3>Целостность</h3>
          {integrity.data && (integrity.data.ok
            ? <Note kind="ok">Размещения совпадают с журналом. Событий: {integrity.data.events}, размещений: {integrity.data.open_placements}.</Note>
            : <Note kind="warning">Найдены расхождения: {integrity.data.problems.join(', ')}</Note>)}
          <ErrorNote error={integrity.error} onRetry={integrity.reload} />
          {health.data && <p className="muted">Версия {health.data.version}. {{ local: 'Работает на этом компьютере', browser: 'Работает внутри этой вкладки, без сервера' }[health.data.auth] ?? 'Вы подключены по сети'}.</p>}
        </section>
      </div>
      <details className="box" open>
        <summary>Что программа умеет сейчас</summary>
        <div className="table-wrap"><table className="table">
          <tbody>
            {capabilities.data?.items.map((c) => (
              <tr key={c.id}><th scope="row">{c.title}</th><td><span className={`status is-${c.status}`}>{STATUS[c.status]}</span></td><td>{c.note}</td></tr>
            ))}
          </tbody>
        </table></div>
      </details>
      {audit.data && (
        <details className="box">
          <summary>Журнал действий</summary>
          <div className="table-wrap"><table className="table"><tbody>{audit.data.items.map((a, i) => <tr key={i}><td>{when(a.at)}</td><td>{a.actor}</td><td className="mono">{a.action}</td><td>{a.target}</td></tr>)}</tbody></table></div>
        </details>
      )}
    </div>
  )
}
