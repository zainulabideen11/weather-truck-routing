import { useEffect, useRef, useState } from 'react'

import type { Layer, Plan, RouteOption } from '../lib/api'
import { clock } from '../lib/format'
import { LEVELS, describeCause } from '../lib/risk'
import { checkpointAt } from '../lib/track'

const HOURS = 48
const PLAY_SECONDS = 20 // time to play the full range
const LAYERS: { id: Layer; label: string }[] = [
  { id: 'risk', label: 'Risk' },
  { id: 'wind', label: 'Wind' },
  { id: 'rain', label: 'Rain' },
  { id: 'snow', label: 'Snow' },
]

interface Props {
  plan: Plan
  route: RouteOption // the selected one, which the truck drives
  ready: boolean
  error: string | null
  layer: Layer
  hour: number
  onLayer: (layer: Layer) => void
  onHour: (hour: number) => void
  onRetry: () => void
}

export function ForecastBar({ plan, route, ready, error, layer, hour, onLayer, onHour, onRetry }: Props) {
  const [playing, setPlaying] = useState(false)
  const current = useRef(hour)

  useEffect(() => {
    current.current = hour
  }, [hour])

  useEffect(() => {
    if (!playing || !ready) return
    let frame = 0
    let last: number | null = null
    const tick = (now: number) => {
      // Start from the frame's own clock: it can be earlier than performance.now().
      last ??= now
      const next = Math.min(HOURS, current.current + ((now - last) / 1000) * (HOURS / PLAY_SECONDS))
      last = now
      current.current = next
      onHour(next)
      if (next < HOURS) frame = requestAnimationFrame(tick)
      else setPlaying(false)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing, ready, onHour])

  function togglePlay() {
    if (!playing && hour >= HOURS) {
      current.current = 0
      onHour(0)
    }
    setPlaying(!playing)
  }

  const moment = Date.parse(plan.departure) + hour * 3_600_000
  const here = checkpointAt(route, moment)
  const running = playing && ready
  return (
    <section className="forecast" aria-label="Forecast along the route">
      <div className="forecast-top">
        <p className="moment">
          <b>+{Math.floor(hour)} h</b> {clock(moment, plan.origin_tz)}
        </p>
        <fieldset className="choices">
          <legend className="hidden">Weather layer</legend>
          {LAYERS.map(({ id, label }) => (
            <label key={id}>
              <input type="radio" name="layer" checked={layer === id} onChange={() => onLayer(id)} />
              <span>{label}</span>
            </label>
          ))}
        </fieldset>
      </div>
      <p className="here">
        {here ? (
          <>
            <i style={{ background: LEVELS[here.level].color }} />
            Truck near mile {Math.round(here.mile)}: <b>{LEVELS[here.level].name} risk</b>. {describeCause(here)}.
          </>
        ) : (
          'The truck has arrived. The map still shows the weather on the roads.'
        )}
      </p>
      <div className="slider">
        <button type="button" className="play" disabled={!ready} onClick={togglePlay} aria-label={running ? 'Pause' : 'Play forecast'}>
          <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
            <path d={running ? 'M7 5h4v14H7zM13 5h4v14h-4z' : 'M8 5v14l11-7z'} fill="currentColor" />
          </svg>
        </button>
        <div className="track">
          <input
            type="range"
            aria-label="Hours after departure"
            aria-valuetext={`${Math.round(hour)} hours after departure`}
            min={0}
            max={HOURS}
            step={0.25}
            value={hour}
            disabled={!ready}
            style={{ '--filled': `${(hour / HOURS) * 100}%` } as React.CSSProperties}
            onChange={(event) => {
              setPlaying(false)
              onHour(Number(event.target.value))
            }}
          />
          <div className="ticks" aria-hidden="true">
            {[0, 12, 24, 36, 48].map((tick) => (
              <span key={tick}>{tick ? `+${tick} h` : 'Departure'}</span>
            ))}
          </div>
        </div>
      </div>
      {error ? (
        <p className="error" role="alert">
          {error} <button type="button" onClick={onRetry}>Load forecast</button>
        </p>
      ) : ready ? (
        <ul className="legend">
          {LEVELS.map((level) => (
            <li key={level.name}>
              <i style={{ background: level.color }} />
              {level.name}
            </li>
          ))}
        </ul>
      ) : (
        <p className="loading" role="status">Loading the 48-hour forecast…</p>
      )}
    </section>
  )
}
