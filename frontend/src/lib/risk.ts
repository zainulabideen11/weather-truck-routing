import type { Checkpoint } from './api'

export const LEVELS = [
  { name: 'Low', color: '#2f9e77' },
  { name: 'Moderate', color: '#edbb1b' },
  { name: 'High', color: '#ef7d1a' },
  { name: 'Severe', color: '#d42a35' },
  { name: 'No Travel', color: '#5b1a5e' },
] as const

export function describeCause(checkpoint: Checkpoint): string {
  if (checkpoint.level === 0) return 'No weather concern'
  const cause = {
    wind: `${checkpoint.wind_mph.toFixed(0)} mph wind`,
    rain: `${checkpoint.rain_in_hr.toFixed(2)} in/hr rain`,
    snow: `${checkpoint.snow_in_hr.toFixed(1)} in/hr snow`,
  }[checkpoint.cause]
  return checkpoint.load_adjusted ? `${cause}, raised for load weight` : cause
}
