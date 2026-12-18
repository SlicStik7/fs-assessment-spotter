import { type KeyboardEvent, useEffect, useId, useRef, useState } from 'react'
import { geocode } from '../api/client.ts'
import type { GeocodeResult } from '../api/types.ts'
import type { PlaceValue } from '../lib/place.ts'
import { inputClass } from '../lib/styles.ts'

const DEBOUNCE_MS = 300
const MIN_QUERY_LENGTH = 3

interface Props {
  label: string
  value: PlaceValue
  onChange: (value: PlaceValue) => void
  errors?: string[]
  placeholder?: string
}

export function PlaceField({ label, value, onChange, errors, placeholder }: Props) {
  const id = useId()
  const listId = `${id}-list`
  const [suggestions, setSuggestions] = useState<GeocodeResult[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const timer = useRef<number | undefined>(undefined)
  const inflight = useRef<AbortController | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(
    () => () => {
      window.clearTimeout(timer.current)
      inflight.current?.abort()
    },
    [],
  )

  function cancelSearch() {
    window.clearTimeout(timer.current)
    inflight.current?.abort()
  }

  // Suggestions are fetched only when the user types, never when the form is filled in code.
  function search(text: string) {
    cancelSearch()
    if (text.trim().length < MIN_QUERY_LENGTH) {
      setSuggestions([])
      setOpen(false)
      return
    }
    timer.current = window.setTimeout(() => {
      const controller = new AbortController()
      inflight.current = controller
      geocode(text.trim(), controller.signal)
        .then((results) => {
          setSuggestions(results)
          setActive(-1)
          // A late answer must not reopen the list once the user has moved on.
          setOpen(results.length > 0 && document.activeElement === inputRef.current)
        })
        .catch(() => {
          // Autocomplete is a convenience: on failure the text is still sent as a query.
          if (!controller.signal.aborted) setOpen(false)
        })
    }, DEBOUNCE_MS)
  }

  function pick(result: GeocodeResult) {
    cancelSearch()
    onChange({ text: result.full_address || result.name, picked: result })
    setOpen(false)
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Escape') {
      cancelSearch()
      if (open) event.preventDefault()
      setOpen(false)
      return
    }
    if (!open || suggestions.length === 0) return
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActive((i) => (i + 1) % suggestions.length)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((i) => (i <= 0 ? suggestions.length - 1 : i - 1))
    } else if (event.key === 'Enter' && active >= 0) {
      event.preventDefault()
      pick(suggestions[active])
    }
  }

  const hasError = Boolean(errors?.length)

  return (
    <div className="relative">
      <label htmlFor={id} className="mb-1 block text-xs font-medium text-slate-600">
        {label}
      </label>
      <input
        ref={inputRef}
        id={id}
        type="text"
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && active >= 0 ? `${listId}-${active}` : undefined}
        aria-invalid={hasError}
        autoComplete="off"
        placeholder={placeholder}
        value={value.text}
        onChange={(event) => {
          onChange({ text: event.target.value, picked: null })
          search(event.target.value)
        }}
        onKeyDown={onKeyDown}
        onFocus={() => suggestions.length > 0 && !value.picked && setOpen(true)}
        onBlur={() => {
          cancelSearch()
          setOpen(false)
        }}
        className={inputClass(hasError)}
      />
      {open && (
        <ul
          id={listId}
          role="listbox"
          className="absolute z-20 mt-1 max-h-64 w-full overflow-auto rounded-md border border-slate-200 bg-white py-1 text-sm shadow-lg"
        >
          {suggestions.map((result, index) => (
            <li
              key={`${result.lat},${result.lon},${index}`}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={index === active}
              // mousedown, not click: it fires before the input's blur closes the list.
              onMouseDown={(event) => {
                event.preventDefault()
                pick(result)
              }}
              onMouseEnter={() => setActive(index)}
              className={`cursor-pointer px-3 py-1.5 ${index === active ? 'bg-sky-50' : ''}`}
            >
              <div className="font-medium text-slate-800">{result.name}</div>
              {result.full_address && result.full_address !== result.name && (
                <div className="truncate text-xs text-slate-500">{result.full_address}</div>
              )}
            </li>
          ))}
        </ul>
      )}
      <FieldErrors errors={errors} />
    </div>
  )
}

export function FieldErrors({ errors }: { errors?: string[] }) {
  if (!errors?.length) return null
  return (
    <ul className="mt-1 space-y-0.5 text-xs text-red-600">
      {errors.map((message) => (
        <li key={message}>{message}</li>
      ))}
    </ul>
  )
}
