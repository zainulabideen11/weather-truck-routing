import { memo, useState } from 'react'
import type { FormEvent } from 'react'

import { searchPlaces } from '../lib/api'
import type { Place, TripInput } from '../lib/api'
import { defaultDeparture } from '../lib/format'
import { PlaceInput } from './PlaceInput'
import type { PlaceValue } from './PlaceInput'

const INTERVALS = [10, 25, 50]
const EXAMPLE: Record<'origin' | 'destination', Place> = {
  origin: { label: 'Chicago, Illinois', lat: 41.87556, lon: -87.62442 },
  destination: { label: 'Denver, Colorado', lat: 39.73924, lon: -104.98486 },
}

interface Props {
  busy: boolean
  error: string | null
  onSubmit: (trip: TripInput) => void
}

export const TripForm = memo(function TripForm({ busy, error, onSubmit }: Props) {
  const [origin, setOrigin] = useState<PlaceValue>({ text: EXAMPLE.origin.label, place: EXAMPLE.origin })
  const [destination, setDestination] = useState<PlaceValue>({
    text: EXAMPLE.destination.label,
    place: EXAMPLE.destination,
  })
  const [departure, setDeparture] = useState(defaultDeparture)
  const [load, setLoad] = useState('42000')
  const [interval, setInterval] = useState(25)
  const [placeError, setPlaceError] = useState<string | null>(null)

  /** Text that wasn't picked from the list resolves to its best match. */
  async function resolve(value: PlaceValue, update: (value: PlaceValue) => void): Promise<Place> {
    if (value.place) return value.place
    const [place] = await searchPlaces(value.text)
    if (!place) throw new Error(`No place found for “${value.text}”. Try adding a state.`)
    update({ text: place.label, place })
    return place
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setPlaceError(null)
    try {
      const [from, to] = await Promise.all([resolve(origin, setOrigin), resolve(destination, setDestination)])
      onSubmit({ origin: from, destination: to, departure, loadLb: Number(load), intervalMiles: interval })
    } catch (problem) {
      setPlaceError(problem instanceof Error ? problem.message : String(problem))
    }
  }

  const shownError = placeError ?? error
  return (
    <form className="trip" onSubmit={submit}>
      <h1>Weather-aware truck routing</h1>
      <PlaceInput id="origin" label="Origin" value={origin} onChange={setOrigin} />
      <PlaceInput id="destination" label="Destination" value={destination} onChange={setDestination} />
      <div className="pair">
        <div className="field">
          <label htmlFor="departure">Departure (origin time)</label>
          <input
            id="departure"
            type="datetime-local"
            required
            value={departure}
            onChange={(event) => setDeparture(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="load">Load weight (lb)</label>
          <input
            id="load"
            type="number"
            required
            min={0}
            max={100000}
            step="any"
            value={load}
            onChange={(event) => setLoad(event.target.value)}
          />
        </div>
      </div>
      <fieldset className="choices">
        <legend>Check weather every</legend>
        {INTERVALS.map((value) => (
          <label key={value}>
            <input
              type="radio"
              name="interval"
              checked={interval === value}
              onChange={() => setInterval(value)}
            />
            <span>{value} mi</span>
          </label>
        ))}
      </fieldset>
      {shownError && (
        <p className="error" role="alert">
          {shownError}
        </p>
      )}
      <button className="primary" type="submit" disabled={busy}>
        {busy ? 'Comparing routes…' : 'Compare routes'}
      </button>
    </form>
  )
})
