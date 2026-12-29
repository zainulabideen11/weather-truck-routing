import type { Checkpoint, RouteOption } from './api'

type LonLat = [number, number]

function gap(a: LonLat, b: LonLat): number {
  const squash = Math.cos((((a[1] + b[1]) / 2) * Math.PI) / 180)
  return Math.hypot((b[0] - a[0]) * squash, b[1] - a[1])
}

/** Returns a function giving the truck's [lon, lat] at a time (ms since epoch). */
export function buildTrack(route: RouteOption): (time: number) => LonLat {
  const line = route.segments.flatMap((segment) => segment.coordinates)
  const along = [0]
  for (let i = 1; i < line.length; i++) along.push(along[i - 1] + gap(line[i - 1], line[i]))
  const total = along[along.length - 1]
  const stops = route.checkpoints.map((c) => ({
    time: Date.parse(c.eta),
    at: (c.mile / route.distance_miles) * total,
  }))

  return (time) => {
    const next = stops.findIndex((stop) => stop.time >= time)
    if (next === 0) return line[0]
    if (next < 0) return line[line.length - 1]
    const [a, b] = [stops[next - 1], stops[next]]
    const target = a.at + (b.at - a.at) * ((time - a.time) / (b.time - a.time || 1))
    let [low, high] = [0, along.length - 1]
    while (high - low > 1) {
      const middle = (low + high) >> 1
      if (along[middle] <= target) low = middle
      else high = middle
    }
    const t = Math.min(1, (target - along[low]) / (along[high] - along[low] || 1))
    return [
      line[low][0] + (line[high][0] - line[low][0]) * t,
      line[low][1] + (line[high][1] - line[low][1]) * t,
    ]
  }
}

/** The checkpoint the truck is closest to at a time, or null once it has arrived. */
export function checkpointAt({ checkpoints }: RouteOption, time: number): Checkpoint | null {
  if (time > Date.parse(checkpoints[checkpoints.length - 1].eta)) return null
  const wait = (c: Checkpoint) => Math.abs(Date.parse(c.eta) - time)
  return checkpoints.reduce((best, c) => (wait(c) < wait(best) ? c : best))
}

/** Whether the destination lies west of the origin. */
export function headsWest({ checkpoints }: RouteOption): boolean {
  return checkpoints[checkpoints.length - 1].lon < checkpoints[0].lon
}

/** The checkpoint furthest from every other route: where this route's label is unambiguous. */
export function labelPoint(route: RouteOption, others: RouteOption[]): LonLat {
  const points = route.checkpoints.map((c): LonLat => [c.lon, c.lat])
  if (!others.length) return points[points.length >> 1]
  const rest = others.flatMap((other) => other.checkpoints.map((c): LonLat => [c.lon, c.lat]))
  const clearance = points.map((p) => Math.min(...rest.map((q) => gap(p, q))))
  return points[clearance.indexOf(Math.max(...clearance))]
}
