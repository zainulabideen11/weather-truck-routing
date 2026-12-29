import { useCallback, useEffect, useRef, useState } from 'react'

import { ForecastBar } from './components/ForecastBar'
import { RouteMap } from './components/RouteMap'
import { RouteResults } from './components/RouteResults'
import { TripForm } from './components/TripForm'
import { fetchHeatmap, planTrip } from './lib/api'
import type { HeatmapData, Layer, Plan, TripInput } from './lib/api'

const message = (error: unknown) => (error instanceof Error ? error.message : String(error))

export function App() {
  const [plan, setPlan] = useState<Plan | null>(null)
  const [trip, setTrip] = useState<TripInput | null>(null) // the trip that the plan answers
  const [planning, setPlanning] = useState(false)
  const [planError, setPlanError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState(0)
  const [focused, setFocused] = useState<number | null>(null)

  const [heatmap, setHeatmap] = useState<HeatmapData | null>(null)
  const [heatmapError, setHeatmapError] = useState<string | null>(null)
  const [heatmapAttempt, setHeatmapAttempt] = useState(0)
  const [layer, setLayer] = useState<Layer>('risk')
  const [hour, setHour] = useState(0)

  const planRequest = useRef<AbortController | null>(null)

  const submit = useCallback(async (trip: TripInput) => {
    planRequest.current?.abort()
    const request = new AbortController()
    planRequest.current = request
    setPlanning(true)
    setPlanError(null)
    try {
      const next = await planTrip(trip, request.signal)
      setPlan(next)
      setTrip(trip)
      setHeatmap(null)
      setHeatmapError(null)
      setHour(0)
      setFocused(null)
      setSelectedId(next.recommended_id ?? next.routes.find((route) => route.rank === 1)!.id)
    } catch (error) {
      if (!request.signal.aborted) setPlanError(message(error))
    } finally {
      if (planRequest.current === request) setPlanning(false)
    }
  }, [])

  // A new plan or a retry cancels the request before it, so weather never lands on the wrong trip.
  useEffect(() => {
    if (!plan) return
    const request = new AbortController()
    fetchHeatmap(plan, request.signal)
      .then(setHeatmap)
      .catch((error) => {
        if (!request.signal.aborted) setHeatmapError(message(error))
      })
    return () => request.abort()
  }, [plan, heatmapAttempt])

  const retryHeatmap = useCallback(() => {
    setHeatmapError(null)
    setHeatmapAttempt((attempt) => attempt + 1)
  }, [])

  const selectRoute = useCallback((id: number) => {
    setSelectedId(id)
    setFocused(null)
  }, [])

  return (
    <div className="app">
      <aside className="panel">
        <TripForm busy={planning} error={planError} onSubmit={submit} />
        {plan && (
          <RouteResults
            plan={plan}
            selectedId={selectedId}
            focused={focused}
            onSelect={selectRoute}
            onFocus={setFocused}
          />
        )}
      </aside>
      <main className="stage">
        <RouteMap
          plan={plan}
          trip={trip}
          selectedId={selectedId}
          focused={focused}
          heatmap={heatmap}
          layer={layer}
          hour={hour}
          onSelect={selectRoute}
          onFocus={setFocused}
        />
        {plan && (
          <ForecastBar
            plan={plan}
            route={plan.routes[selectedId]}
            ready={heatmap !== null}
            error={heatmapError}
            layer={layer}
            hour={hour}
            onLayer={setLayer}
            onHour={setHour}
            onRetry={retryHeatmap}
          />
        )}
        {planning && (
          <p className="working" role="status">
            Finding truck routes and checking the weather along each one…
          </p>
        )}
      </main>
    </div>
  )
}
