export function duration(seconds: number): string {
  const minutes = Math.round(seconds / 60)
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min`
}

export function miles(value: number): string {
  return `${Math.round(value).toLocaleString('en-US')} mi`
}

const formatters = new Map<string, Intl.DateTimeFormat>()

/** "Tue 6:00 AM CST" in the given zone. */
export function clock(moment: string | number, timeZone: string): string {
  let formatter = formatters.get(timeZone)
  if (!formatter) {
    formatter = new Intl.DateTimeFormat('en-US', {
      timeZone,
      weekday: 'short',
      hour: 'numeric',
      minute: '2-digit',
      timeZoneName: 'short',
    })
    formatters.set(timeZone, formatter)
  }
  return formatter.format(new Date(moment)).replace(',', '')
}

/** Tomorrow at 6 AM, as a datetime-local value. */
export function defaultDeparture(): string {
  const day = new Date()
  day.setDate(day.getDate() + 1)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}T06:00`
}
