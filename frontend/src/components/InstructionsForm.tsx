import { useId, useState } from 'react'

const buttonStyle = 'rounded-lg bg-indigo-400 px-4 py-3 text-sm font-bold text-slate-950 hover:bg-indigo-300 disabled:cursor-not-allowed disabled:bg-slate-700 disabled:text-slate-300 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-indigo-300'

interface Props {
  label: string
  help: string
  placeholder: string
  limit: number
  button: string
  busy: boolean
  onSubmit: (value: string) => void
}

export function InstructionsForm({ label, help, placeholder, limit, button, busy, onSubmit }: Props) {
  const id = useId()
  const [value, setValue] = useState('')
  const [attempted, setAttempted] = useState(false)
  const count = Array.from(value).length
  const valid = Array.from(value.trim()).length >= 5 && count <= limit
  const invalid = attempted && !valid

  return (
    <form className="flex flex-col gap-3" noValidate onSubmit={event => {
      event.preventDefault()
      setAttempted(true)
      if (valid && !busy) onSubmit(value.trim())
    }}>
      <div>
        <label htmlFor={id} className="block text-base font-semibold text-slate-100">{label}</label>
        <p id={`${id}-help`} className="mt-1 text-sm leading-6 text-slate-300">{help}</p>
      </div>
      <textarea
        id={id}
        value={value}
        onChange={event => setValue(event.target.value)}
        placeholder={placeholder}
        readOnly={busy}
        aria-invalid={invalid}
        aria-describedby={`${id}-help ${id}-count${invalid ? ` ${id}-error` : ''}`}
        rows={limit === 5000 ? 7 : 4}
        className="w-full resize-y rounded-lg border border-slate-600 bg-slate-950 px-3 py-3 text-base leading-7 text-slate-100 placeholder:text-slate-400 focus-visible:outline-2 focus-visible:outline-indigo-300"
      />
      <div id={`${id}-count`} className={`text-right text-sm tabular-nums ${count > limit ? 'text-rose-300' : 'text-slate-300'}`}>
        {count.toLocaleString()} / {limit.toLocaleString()}
      </div>
      {invalid && <p id={`${id}-error`} role="alert" className="text-sm text-rose-300">
        Enter between 5 and {limit.toLocaleString()} characters.
      </p>}
      <button className={buttonStyle} disabled={busy}>{button}</button>
    </form>
  )
}
