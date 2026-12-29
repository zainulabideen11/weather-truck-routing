import type { HeatmapData } from './api'

const MILES_PER_DEGREE = 69
const LONG_SIDE_PX = 360
const FADE_START = 0.6 // share of the radius where the corridor edge starts to fade

const mercatorY = (lat: number) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360))
const latitudeAt = (y: number) => (Math.atan(Math.exp(y)) * 360) / Math.PI - 90

/** Severity -> RGBA. The colour turns at each whole number, where the level changes. */
const RAMP: [number, number[]][] = [
  [0, [150, 205, 195, 0.3]],
  [0.5, [92, 184, 160, 0.45]],
  [0.92, [47, 158, 119, 0.55]],
  [1, [242, 204, 60, 0.65]],
  [2, [239, 125, 26, 0.75]],
  [3, [212, 42, 53, 0.8]],
  [4, [91, 26, 94, 0.85]],
]
const LUT_SIZE = 401 // steps of 0.01

const COLORS = (() => {
  const lut = new Uint8ClampedArray(LUT_SIZE * 4)
  for (let i = 0; i < LUT_SIZE; i++) {
    const severity = i / 100
    const next = Math.max(1, RAMP.findIndex(([stop]) => stop >= severity))
    const [from, a] = RAMP[next - 1]
    const [to, b] = RAMP[next]
    const t = (severity - from) / (to - from)
    for (let c = 0; c < 4; c++) {
      const value = a[c] + (b[c] - a[c]) * t
      lut[i * 4 + c] = c === 3 ? value * 255 : value
    }
  }
  return lut
})()

export interface HeatmapField {
  width: number
  height: number
  /** Corner coordinates for a MapLibre canvas source: NW, NE, SE, SW as [lon, lat]. */
  corners: [[number, number], [number, number], [number, number], [number, number]]
  /** Severity at a canvas pixel, or null outside the corridor. */
  severityAt(frames: number[][], hour: number, x: number, y: number): number | null
  paint(frames: number[][], hour: number, rgba: Uint8ClampedArray): void
}

/**
 * Precomputes, for every pixel in the corridor, which four grid nodes it blends and
 * how strongly. Painting a frame is then one weighted sum per pixel, cheap enough to
 * follow the slider at full frame rate.
 */
export function buildField(data: HeatmapData, corridor: [number, number][]): HeatmapField {
  const reach = data.radius_miles / MILES_PER_DEGREE
  let [south, north, west, east] = [90, -90, 180, -180]
  for (const [lat, lon] of corridor) {
    const lonReach = reach / Math.cos((lat * Math.PI) / 180)
    south = Math.min(south, lat - reach)
    north = Math.max(north, lat + reach)
    west = Math.min(west, lon - lonReach)
    east = Math.max(east, lon + lonReach)
  }

  // Pixels are even in Web Mercator, so the canvas lines up with the map.
  const top = mercatorY(north)
  const spanY = top - mercatorY(south)
  const spanX = ((east - west) * Math.PI) / 180
  const pxPerUnit = LONG_SIDE_PX / Math.max(spanX, spanY)
  const width = Math.max(2, Math.round(spanX * pxPerUnit))
  const height = Math.max(2, Math.round(spanY * pxPerUnit))
  const lonOf = (x: number) => west + ((x + 0.5) / width) * (east - west)
  const latOf = (y: number) => latitudeAt(top - ((y + 0.5) / height) * spanY)

  // Distance from each pixel to the nearest corridor point, as a share of the radius.
  const nearness = new Float32Array(width * height).fill(Infinity)
  for (const [lat, lon] of corridor) {
    const squash = Math.cos((lat * Math.PI) / 180)
    const centreX = ((lon - west) / (east - west)) * width
    const centreY = ((top - mercatorY(lat)) / spanY) * height
    const pxRadius = Math.ceil((reach / squash / (east - west)) * width) + 1
    for (let y = Math.max(0, Math.floor(centreY - pxRadius)); y < Math.min(height, centreY + pxRadius); y++) {
      const dLat = latOf(y) - lat
      for (let x = Math.max(0, Math.floor(centreX - pxRadius)); x < Math.min(width, centreX + pxRadius); x++) {
        const distance = Math.hypot(dLat, (lonOf(x) - lon) * squash) / reach
        if (distance < nearness[y * width + x]) nearness[y * width + x] = distance
      }
    }
  }

  const nodeIndex = new Map(
    data.nodes.map(([lat, lon], i) => [`${Math.round(lat / data.step)}:${Math.round(lon / data.step)}`, i]),
  )
  const pixels: number[] = []
  const opacity: number[] = []
  const nodes: number[] = []
  const weights: number[] = []
  for (let y = 0; y < height; y++) {
    const row = latOf(y) / data.step
    const row0 = Math.floor(row)
    for (let x = 0; x < width; x++) {
      const distance = nearness[y * width + x]
      if (distance >= 1) continue
      const col = lonOf(x) / data.step
      const col0 = Math.floor(col)
      const corners = [0, 1, 2, 3].map((k) => {
        const [dRow, dCol] = [k >> 1, k & 1]
        const node = nodeIndex.get(`${row0 + dRow}:${col0 + dCol}`)
        const weight = (dRow ? row - row0 : 1 - row + row0) * (dCol ? col - col0 : 1 - col + col0)
        return { node: node ?? 0, weight: node === undefined ? 0 : weight }
      })
      const total = corners.reduce((sum, c) => sum + c.weight, 0)
      if (total < 1e-6) continue
      const fade = Math.min(1, (1 - distance) / (1 - FADE_START))
      pixels.push(y * width + x)
      opacity.push(fade * fade * (3 - 2 * fade))
      for (const corner of corners) {
        nodes.push(corner.node)
        weights.push(corner.weight / total)
      }
    }
  }

  const pixelIndex = Uint32Array.from(pixels)
  const pixelOpacity = Float32Array.from(opacity)
  const pixelNodes = Uint16Array.from(nodes)
  const pixelWeights = Float32Array.from(weights)
  const values = new Float32Array(data.nodes.length)

  function blendHours(frames: number[][], hour: number) {
    const from = Math.min(Math.floor(hour), frames.length - 1)
    const to = Math.min(from + 1, frames.length - 1)
    const t = hour - from
    for (let i = 0; i < values.length; i++) {
      values[i] = frames[from][i] + (frames[to][i] - frames[from][i]) * t
    }
  }

  const sum = (k: number) =>
    values[pixelNodes[k]] * pixelWeights[k] +
    values[pixelNodes[k + 1]] * pixelWeights[k + 1] +
    values[pixelNodes[k + 2]] * pixelWeights[k + 2] +
    values[pixelNodes[k + 3]] * pixelWeights[k + 3]

  return {
    width,
    height,
    corners: [
      [west, north],
      [east, north],
      [east, south],
      [west, south],
    ],
    severityAt(frames, hour, x, y) {
      const p = pixelIndex.indexOf(y * width + x)
      if (p < 0) return null
      blendHours(frames, hour)
      return sum(p * 4)
    },
    paint(frames, hour, rgba) {
      blendHours(frames, hour)
      for (let p = 0; p < pixelIndex.length; p++) {
        const color = Math.min(LUT_SIZE - 1, Math.round(sum(p * 4) * 100)) * 4
        const out = pixelIndex[p] * 4
        rgba[out] = COLORS[color]
        rgba[out + 1] = COLORS[color + 1]
        rgba[out + 2] = COLORS[color + 2]
        rgba[out + 3] = COLORS[color + 3] * pixelOpacity[p]
      }
    },
  }
}
