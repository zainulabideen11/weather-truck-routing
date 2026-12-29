import { describe, expect, it } from 'vitest'

import type { HeatmapData, RouteOption } from './api'
import { clock, duration } from './format'
import { buildField } from './heatmapField'
import { buildTrack, checkpointAt, headsWest } from './track'

const nodes: [number, number][] = []
for (let row = 156; row <= 164; row++) for (let col = -404; col <= -396; col++) nodes.push([row / 4, col / 4])

// Severity rises from west to east, and doubles over the first hour.
const hour0 = nodes.map(([, lon]) => lon + 101)
const frames = [hour0, hour0.map((v) => v * 2)]
const data = { start: '', step: 0.25, radius_miles: 35, nodes, layers: {} } as unknown as HeatmapData

describe('heatmap field', () => {
  const field = buildField(data, [[40, -100]])
  const [x, y] = [field.width >> 1, field.height >> 1]

  it('interpolates between nodes and between hours', () => {
    expect(field.severityAt(frames, 0, x, y)).toBeCloseTo(1, 1)
    expect(field.severityAt(frames, 0.5, x, y)).toBeCloseTo(1.5, 1)
    expect(field.severityAt(frames, 1, x, y)).toBeCloseTo(2, 1)
  })

  it('leaves everything outside the corridor transparent', () => {
    const rgba = new Uint8ClampedArray(field.width * field.height * 4)
    field.paint(frames, 0, rgba)
    expect(rgba[3]).toBe(0)
    expect(rgba[(y * field.width + x) * 4 + 3]).toBeGreaterThan(100)
  })
})

describe('truck track', () => {
  const at = (hour: number) => `2026-01-05T${String(hour).padStart(2, '0')}:00:00Z`
  const route = {
    distance_miles: 100,
    segments: [{ level: 0, coordinates: [[-100, 40], [-98, 40]] }],
    checkpoints: [
      { mile: 0, eta: at(0) },
      { mile: 50, eta: at(1) },
      { mile: 100, eta: at(4) },
    ],
  } as unknown as RouteOption

  it('follows the checkpoint ETAs and stops at the ends', () => {
    const position = buildTrack(route)
    expect(position(Date.parse(at(1)))[0]).toBeCloseTo(-99)
    expect(position(Date.parse('2026-01-05T02:30:00Z'))[0]).toBeCloseTo(-98.5)
    expect(position(Date.parse(at(9)))[0]).toBe(-98)
  })

  it('names the nearest checkpoint until arrival', () => {
    expect(checkpointAt(route, Date.parse(at(0)))?.mile).toBe(0)
    expect(checkpointAt(route, Date.parse(at(2)))?.mile).toBe(50)
    expect(checkpointAt(route, Date.parse(at(4)))?.mile).toBe(100)
    expect(checkpointAt(route, Date.parse(at(5)))).toBeNull()
  })
})

describe('truck direction', () => {
  const between = (...lons: number[]) => ({ checkpoints: lons.map((lon) => ({ lon })) }) as unknown as RouteOption

  it('faces the destination, whatever the bends between', () => {
    expect(headsWest(between(-88, -86, -105))).toBe(true)
    expect(headsWest(between(-105, -106, -88))).toBe(false)
  })
})

describe('formatting', () => {
  it('rolls minutes over to hours', () => expect(duration(3599)).toBe('1 h 00 min'))
  it('uses the given time zone', () =>
    expect(clock('2026-01-05T12:00:00Z', 'America/Chicago')).toMatch(/^Mon 6:00\sAM CST$/))
})
