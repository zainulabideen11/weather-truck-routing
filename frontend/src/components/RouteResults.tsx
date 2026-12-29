import { memo, useEffect, useRef } from 'react'

import type { Plan, RouteOption } from '../lib/api'
import { clock, duration, miles } from '../lib/format'
import { LEVELS } from '../lib/risk'

interface Props {
  plan: Plan
  selectedId: number
  focused: number | null
  onSelect: (id: number) => void
  onFocus: (checkpoint: number) => void
}

export const RouteResults = memo(function RouteResults(props: Props) {
  const { plan, selectedId, onSelect } = props
  const ranked = [...plan.routes].sort((a, b) => a.rank - b.rank)
  const selected = plan.routes[selectedId]
  return (
    <section className="results">
      <p className={plan.recommended_id === null ? 'verdict blocked' : 'verdict'} role="status">
        {plan.recommended_id === null ? (
          plan.reason
        ) : (
          <>
            <strong>Take {plan.routes[plan.recommended_id].name}.</strong> {plan.reason}
          </>
        )}
      </p>
      {!plan.for_trucks && (
        <p className="notice" role="alert">
          Truck routing is unavailable, so these are car routes. Check bridge heights, weight limits and truck
          bans before you drive one.
        </p>
      )}
      {plan.routes.length < 3 && (
        <p className="notice">
          Only {plan.routes.length === 1 ? 'one sensible route was' : 'two sensible routes were'} found for this
          trip.
        </p>
      )}
      <ul className="routes">
        {ranked.map((route) => (
          <li key={route.id}>
            <RouteCard
              route={route}
              plan={plan}
              selected={route.id === selectedId}
              onSelect={() => onSelect(route.id)}
            />
          </li>
        ))}
      </ul>
      <p className="fine">
        Times are driving time only. Add your own rest breaks, or set a later departure to see their effect.
      </p>
      <CheckpointTable {...props} route={selected} />
    </section>
  )
})

interface CardProps {
  route: RouteOption
  plan: Plan
  selected: boolean
  onSelect: () => void
}

function RouteCard({ route, plan, selected, onSelect }: CardProps) {
  const present = LEVELS.map((level, i) => ({ ...level, miles: route.miles_by_level[i] })).filter(
    (level) => level.miles > 0,
  )
  return (
    <button type="button" className="route" aria-pressed={selected} onClick={onSelect}>
      <span className="route-head">
        <span className="route-name">{route.name}</span>
        {route.id === plan.recommended_id && <span className="tag good">Recommended</span>}
        {route.blocked && <span className="tag bad">No Travel</span>}
      </span>
      <span className="route-facts">
        <b>{duration(route.duration_seconds)}</b>
        <span>{miles(route.distance_miles)}</span>
        <span>Average risk {route.average_risk.toFixed(1)} of 4</span>
      </span>
      <span className="route-arrival">Arrives {clock(route.arrival, plan.destination_tz)}</span>
      <span className="bar" aria-hidden="true">
        {present.map((level) => (
          <span key={level.name} style={{ flexGrow: level.miles, background: level.color }} />
        ))}
      </span>
      <span className="split">
        {present.map((level) => (
          <span key={level.name}>
            <i style={{ background: level.color }} />
            {level.name} {miles(level.miles)}
          </span>
        ))}
      </span>
    </button>
  )
}

function CheckpointTable({ plan, route, focused, onFocus }: Props & { route: RouteOption }) {
  const body = useRef<HTMLTableSectionElement>(null)

  useEffect(() => {
    if (focused !== null) body.current?.rows[focused]?.scrollIntoView({ block: 'nearest' })
  }, [focused])

  return (
    <div className="checkpoints">
      <h2>Checkpoints on {route.name}</h2>
      <table>
        <thead>
          <tr>
            <th>Mile</th>
            <th>ETA</th>
            <th>Risk</th>
            <th title="Sustained wind, mph">Wind</th>
            <th title="Inches per hour">Rain</th>
            <th title="Inches per hour">Snow</th>
          </tr>
        </thead>
        <tbody ref={body}>
          {route.checkpoints.map((checkpoint, i) => (
            <tr key={checkpoint.mile} className={i === focused ? 'on' : undefined} onClick={() => onFocus(i)}>
              <td>
                <button type="button" onClick={() => onFocus(i)}>
                  {Math.round(checkpoint.mile)}
                </button>
              </td>
              <td>{clock(checkpoint.eta, plan.origin_tz)}</td>
              <td>
                <i style={{ background: LEVELS[checkpoint.level].color }} />
                {LEVELS[checkpoint.level].name}
              </td>
              <td>{checkpoint.wind_mph.toFixed(0)}</td>
              <td>{checkpoint.rain_in_hr.toFixed(2)}</td>
              <td>{checkpoint.snow_in_hr.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="fine">Wind in mph, rain and snow in inches per hour.</p>
    </div>
  )
}
