export type Level = 0 | 1 | 2 | 3 | 4

export interface Place {
  label: string
  lat: number
  lon: number
}

export interface Checkpoint {
  mile: number
  lat: number
  lon: number
  eta: string
  level: Level
  cause: 'wind' | 'rain' | 'snow'
  load_adjusted: boolean
  wind_mph: number
  gust_mph: number
  rain_in_hr: number
  snow_in_hr: number
}

export interface RouteOption {
  id: number
  name: string
  rank: number
  distance_miles: number
  duration_seconds: number
  arrival: string
  blocked: boolean
  average_risk: number
  miles_by_level: number[]
  checkpoints: Checkpoint[]
  segments: { level: Level; coordinates: [number, number][] }[]
}

export interface Plan {
  departure: string
  origin_tz: string
  destination_tz: string
  load_lb: number
  interval_miles: number
  for_trucks: boolean
  recommended_id: number | null
  reason: string
  routes: RouteOption[]
  corridor: [number, number][] // [lat, lon]
}

export type Layer = 'risk' | 'wind' | 'rain' | 'snow'

export interface HeatmapData {
  start: string
  step: number // degrees between grid nodes
  radius_miles: number
  nodes: [number, number][] // [lat, lon]
  layers: Record<Layer, number[][]> // [hour][node], severity 0 to 4
}

export interface TripInput {
  origin: Place
  destination: Place
  departure: string // wall-clock time at the origin, "YYYY-MM-DDTHH:mm"
  loadLb: number
  intervalMiles: number
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api/${path}`, init)
  } catch (error) {
    if (init.signal?.aborted) throw error
    throw new Error("Can't reach the server. Check your connection and try again.")
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.detail ?? 'The server had a problem. Try again in a moment.')
  return body as T
}

function post<T>(path: string, data: unknown, signal: AbortSignal): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
    signal,
  })
}

export async function searchPlaces(query: string, signal?: AbortSignal): Promise<Place[]> {
  const data = await request<{ places: Place[] }>(`places?q=${encodeURIComponent(query)}`, { signal })
  return data.places
}

export function planTrip(trip: TripInput, signal: AbortSignal): Promise<Plan> {
  return post(
    'plan',
    {
      origin: [trip.origin.lat, trip.origin.lon],
      destination: [trip.destination.lat, trip.destination.lon],
      departure: trip.departure,
      load_lb: trip.loadLb,
      interval_miles: trip.intervalMiles,
    },
    signal,
  )
}

export function fetchHeatmap(plan: Plan, signal: AbortSignal): Promise<HeatmapData> {
  return post(
    'heatmap',
    { corridor: plan.corridor, start: plan.departure, load_lb: plan.load_lb },
    signal,
  )
}
