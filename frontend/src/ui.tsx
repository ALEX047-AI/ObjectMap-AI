import { useEffect, useRef, type ReactNode } from 'react'
import { errorText } from './lib/api'

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal() // нативный диалог сам удерживает фокус и закрывается по Escape
    return () => dialog.close()
  }, [])
  return (
    <dialog ref={ref} className={wide ? 'wide' : ''} aria-label={title} onCancel={(e) => (e.preventDefault(), onClose())}>
      <header>
        <h2>{title}</h2>
        <button type="button" className="quiet" onClick={onClose} aria-label="Закрыть">✕</button>
      </header>
      {children}
    </dialog>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  )
}

export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (!error) return null
  return (
    <div className="note is-error" role="alert">
      <p>{errorText(error)}</p>
      {onRetry && <button type="button" onClick={onRetry}>Повторить</button>}
    </div>
  )
}

export function Note({ kind = 'info', children }: { kind?: 'info' | 'warning' | 'ok'; children: ReactNode }) {
  return <div className={`note is-${kind}`} role={kind === 'ok' ? 'status' : undefined}>{children}</div>
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <strong>{title}</strong>
      {children}
    </div>
  )
}

export function Segmented<T extends string>({ value, options, onChange, label }: { value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void; label: string }) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map(([id, text]) => (
        <button key={id} type="button" aria-pressed={value === id} onClick={() => onChange(id)}>{text}</button>
      ))}
    </div>
  )
}

/** Числовое поле: пустое значение означает «не измерено», запятая принимается как десятичный разделитель. */
export function NumberInput({ value, onCommit, label, disabled }: { value: number | null; onCommit: (v: number | null) => void; label: string; disabled?: boolean }) {
  const text = value === null ? '' : String(value).replace('.', ',')
  return (
    <input
      key={text}
      aria-label={label}
      inputMode="decimal"
      defaultValue={text}
      disabled={disabled}
      placeholder="не измерено"
      onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
      onBlur={(e) => {
        const raw = e.currentTarget.value.trim().replace(',', '.')
        const next = raw === '' ? null : Number(raw)
        if (next !== null && !Number.isFinite(next)) e.currentTarget.value = text
        else if (next !== value) onCommit(next)
      }}
    />
  )
}
