import { useEffect, useState } from 'react'
import type { KeyboardEvent } from 'react'

import { searchPlaces } from '../lib/api'
import type { Place } from '../lib/api'

export interface PlaceValue {
  text: string
  place: Place | null // null until a suggestion is picked
}

interface Props {
  id: string
  label: string
  value: PlaceValue
  onChange: (value: PlaceValue) => void
}

export function PlaceInput({ id, label, value, onChange }: Props) {
  const [options, setOptions] = useState<Place[]>([])
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const { text, place } = value

  useEffect(() => {
    if (place || text.trim().length < 3) return
    const request = new AbortController()
    const timer = setTimeout(() => {
      searchPlaces(text, request.signal)
        .then((places) => {
          setOptions(places)
          setActive(0)
        })
        .catch(() => setOptions([])) // submitting reports the problem
    }, 250)
    return () => {
      clearTimeout(timer)
      request.abort()
    }
  }, [text, place])

  function pick(choice: Place) {
    onChange({ text: choice.label, place: choice })
    setOptions([])
    setOpen(false)
  }

  function onKeyDown(event: KeyboardEvent) {
    if (!expanded) return
    if (event.key === 'ArrowDown') setActive((active + 1) % options.length)
    else if (event.key === 'ArrowUp') setActive((active + options.length - 1) % options.length)
    else if (event.key === 'Enter') pick(options[active])
    else if (event.key === 'Escape') setOpen(false)
    else return
    event.preventDefault()
  }

  const expanded = open && options.length > 0
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        role="combobox"
        aria-expanded={expanded}
        aria-controls={`${id}-options`}
        aria-autocomplete="list"
        aria-activedescendant={expanded ? `${id}-${active}` : undefined}
        autoComplete="off"
        required
        placeholder="City or address"
        value={text}
        onChange={(event) => {
          onChange({ text: event.target.value, place: null })
          if (event.target.value.trim().length < 3) setOptions([])
          setOpen(true)
        }}
        onFocus={(event) => event.target.select()}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      {expanded && (
        <ul id={`${id}-options`} role="listbox" className="options">
          {options.map((option, i) => (
            <li
              key={option.label}
              id={`${id}-${i}`}
              role="option"
              aria-selected={i === active}
              // Before the input's blur closes the list.
              onPointerDown={(event) => {
                event.preventDefault()
                pick(option)
              }}
            >
              {option.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
