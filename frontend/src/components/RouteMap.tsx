import type { FeatureCollection } from 'geojson'
import { GeoJSONSource, LngLatBounds, Map as MapLibre, Marker, NavigationControl, Popup, setWorkerUrl } from 'maplibre-gl'
import type { CanvasSource, ExpressionSpecification, MapLayerMouseEvent } from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { useEffect, useMemo, useRef, useState } from 'react'

import type { Checkpoint, HeatmapData, Layer, Plan, TripInput } from '../lib/api'
import { clock, duration } from '../lib/format'
import { buildField } from '../lib/heatmapField'
import { LEVELS, describeCause } from '../lib/risk'
import { buildTrack, headsWest, labelPoint } from '../lib/track'

// Vite has to bundle the worker itself: MapLibre looks for it next to its own file.
setWorkerUrl(workerUrl)

const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron'
const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] }
const LEVEL_COLOR = [
  'match',
  ['get', 'level'],
  ...LEVELS.flatMap((level, i) => [i, level.color]),
  '#888',
] as unknown as ExpressionSpecification

interface Props {
  plan: Plan | null
  trip: TripInput | null
  selectedId: number
  focused: number | null
  heatmap: HeatmapData | null
  layer: Layer
  hour: number
  onSelect: (id: number) => void
  onFocus: (checkpoint: number) => void
}

export function RouteMap({ plan, trip, selectedId, focused, heatmap, layer, hour, onSelect, onFocus }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const [map, setMap] = useState<MapLibre | null>(null) // set once its style has loaded
  const selected = plan?.routes[selectedId] ?? null

  useEffect(() => {
    const instance = new MapLibre({
      container: container.current!,
      style: STYLE_URL,
      bounds: [-125, 25, -66, 49],
      attributionControl: {
        compact: true,
        customAttribution: 'Routing: Valhalla, OSRM. Weather: Open-Meteo',
      },
      dragRotate: false,
      pitchWithRotate: false,
    })
    instance.touchZoomRotate.disableRotation()
    instance.addControl(new NavigationControl({ showCompass: false }), 'top-right')
    instance.on('load', () => {
      // On a phone the open credits would cover the forecast bar; the (i) button reopens them.
      if (instance.getContainer().clientWidth < 600) {
        container.current?.querySelector('.maplibregl-ctrl-attrib')?.classList.remove('maplibregl-compact-show')
      }
      addRouteLayers(instance)
      setMap(instance)
    })
    return () => {
      setMap(null)
      instance.remove()
    }
  }, [])

  // Route and checkpoint data, and the camera, change only with the plan.
  useEffect(() => {
    if (!map) return
    const routes = plan?.routes ?? []
    map.getSource<GeoJSONSource>('routes')!.setData({
      type: 'FeatureCollection',
      features: routes.flatMap((route) =>
        route.segments.map(({ level, coordinates }) => ({
          type: 'Feature' as const,
          properties: { route: route.id, level },
          geometry: { type: 'LineString' as const, coordinates },
        })),
      ),
    })
    map.getSource<GeoJSONSource>('checkpoints')!.setData({
      type: 'FeatureCollection',
      features: routes.flatMap((route) =>
        route.checkpoints.map(({ level, lon, lat }, index) => ({
          type: 'Feature' as const,
          properties: { route: route.id, level, index },
          geometry: { type: 'Point' as const, coordinates: [lon, lat] },
        })),
      ),
    })
    if (!routes.length) return
    const bounds = new LngLatBounds()
    for (const route of routes) {
      for (const segment of route.segments) for (const point of segment.coordinates) bounds.extend(point)
    }
    // Leave room for the labels around the routes and the forecast bar below.
    const side = map.getContainer().clientWidth < 600 ? 64 : 110
    map.fitBounds(bounds, { padding: { top: 60, right: side, left: side, bottom: 230 }, duration: 800 })
  }, [map, plan])

  // The selected route is drawn on top, cased and wider.
  useEffect(() => {
    if (!map) return
    map.setFilter('routes-other', ['!=', ['get', 'route'], selectedId])
    map.setFilter('checkpoints-other', ['!=', ['get', 'route'], selectedId])
    for (const id of ['route-casing', 'route-selected', 'checkpoints-selected']) {
      map.setFilter(id, ['==', ['get', 'route'], selectedId])
    }
  }, [map, selectedId])

  useEffect(() => {
    if (!map) return
    const pickRoute = (event: MapLayerMouseEvent) => {
      // A checkpoint under the pointer wins over the line.
      if (map.queryRenderedFeatures(event.point, { layers: ['checkpoints-selected'] }).length) return
      onSelect(event.features![0].properties.route)
    }
    const pickCheckpoint = (event: MapLayerMouseEvent) => onFocus(event.features![0].properties.index)
    const pointer = () => (map.getCanvas().style.cursor = 'pointer')
    const reset = () => (map.getCanvas().style.cursor = '')
    const subscriptions = [
      map.on('click', 'routes-hit', pickRoute),
      map.on('click', 'checkpoints-selected', pickCheckpoint),
      ...['routes-hit', 'checkpoints-selected'].flatMap((id) => [
        map.on('mouseenter', id, pointer),
        map.on('mouseleave', id, reset),
      ]),
    ]
    return () => subscriptions.forEach((subscription) => subscription.unsubscribe())
  }, [map, onSelect, onFocus])

  // Where the trip starts and ends.
  useEffect(() => {
    if (!map || !plan || !trip) return
    const { checkpoints } = plan.routes[0]
    const markers = [
      endMarker('Start', trip.origin.label, checkpoints[0]),
      endMarker('End', trip.destination.label, checkpoints[checkpoints.length - 1]),
    ]
    markers.forEach((marker) => marker.addTo(map))
    return () => markers.forEach((marker) => marker.remove())
  }, [map, plan, trip])

  // A label on each route, where it is furthest from the others.
  useEffect(() => {
    if (!map || !plan) return
    const markers = plan.routes.map((route) => {
      const element = document.createElement('button')
      element.type = 'button'
      element.className = route.id === selectedId ? 'route-label on' : 'route-label'
      const name = document.createElement('b')
      name.textContent = route.name
      const worst = route.miles_by_level.findLastIndex((value) => value > 0)
      const facts = document.createElement('span')
      facts.textContent = `${duration(route.duration_seconds)}, worst risk ${LEVELS[worst].name}`
      element.append(name, facts)
      element.addEventListener('click', (event) => {
        event.stopPropagation()
        onSelect(route.id)
      })
      const others = plan.routes.filter((other) => other !== route)
      return new Marker({ element, anchor: 'bottom', offset: [0, -10] })
        .setLngLat(labelPoint(route, others))
        .addTo(map)
    })
    return () => markers.forEach((marker) => marker.remove())
  }, [map, plan, selectedId, onSelect])

  useEffect(() => {
    if (!map || !plan || !selected || focused === null) return
    const checkpoint = selected.checkpoints[focused]
    const popup = new Popup({ offset: 12, maxWidth: '260px', closeOnClick: false })
      .setLngLat([checkpoint.lon, checkpoint.lat])
      .setDOMContent(checkpointCard(checkpoint, plan.origin_tz))
      .addTo(map)
    map.easeTo({ center: [checkpoint.lon, checkpoint.lat], duration: 500 })
    return () => {
      popup.remove()
    }
  }, [map, plan, selected, focused])

  // Heatmap: a small canvas stretched over the corridor by the map.
  const surface = useMemo(() => {
    if (!heatmap || !plan) return null
    const field = buildField(heatmap, plan.corridor)
    const canvas = document.createElement('canvas')
    canvas.width = field.width
    canvas.height = field.height
    const context = canvas.getContext('2d')!
    return { field, canvas, context, image: context.createImageData(field.width, field.height) }
  }, [heatmap, plan])

  useEffect(() => {
    if (!map || !surface) return
    map.addSource('heatmap', {
      type: 'canvas',
      canvas: surface.canvas,
      coordinates: surface.field.corners,
      animate: false,
    })
    map.addLayer(
      {
        id: 'heatmap',
        type: 'raster',
        source: 'heatmap',
        paint: { 'raster-fade-duration': 0, 'raster-resampling': 'linear' },
      },
      'routes-other',
    )
    return () => {
      if (!map.getStyle()) return // the map itself was removed first
      map.removeLayer('heatmap')
      map.removeSource('heatmap')
    }
  }, [map, surface])

  useEffect(() => {
    if (!map || !surface || !heatmap) return
    const { field, context, image } = surface
    field.paint(heatmap.layers[layer], hour, image.data)
    context.putImageData(image, 0, 0)
    const source = map.getSource<CanvasSource>('heatmap')
    // play() then pause() uploads the canvas once, without a permanent render loop.
    source?.play()
    source?.pause()
    map.triggerRepaint()
  }, [map, surface, heatmap, layer, hour])

  // The truck, where it will be at the hour on the slider.
  const position = useMemo(() => (selected ? buildTrack(selected) : null), [selected])
  const truck = useRef<Marker | null>(null)
  useEffect(() => {
    if (!map || !position || !selected) return
    const element = document.createElement('div')
    // The icon is drawn facing right. It keeps facing the destination on every bend.
    element.className = headsWest(selected) ? 'truck west' : 'truck'
    element.title = 'Your truck at this hour'
    element.innerHTML =
      '<svg viewBox="0 0 24 24" width="20" height="20"><path fill="currentColor" d="M2 6h12v10H2zM15 9h4l3 4v3h-7z"/><circle cx="7" cy="17.5" r="2.2" fill="currentColor" stroke="#063d4a"/><circle cx="17.5" cy="17.5" r="2.2" fill="currentColor" stroke="#063d4a"/></svg>'
    truck.current = new Marker({ element }).setLngLat(position(0)).addTo(map)
    return () => {
      truck.current?.remove()
      truck.current = null
    }
  }, [map, position, selected])

  useEffect(() => {
    if (plan && position) truck.current?.setLngLat(position(Date.parse(plan.departure) + hour * 3_600_000))
  }, [map, plan, position, hour])

  return <div ref={container} className="map" />
}

function addRouteLayers(map: MapLibre) {
  // Under the place names, so that towns stay readable.
  const firstLabel = map.getStyle().layers.find((layer) => layer.type === 'symbol')?.id
  const round = { 'line-cap': 'round', 'line-join': 'round' } as const
  map.addSource('routes', { type: 'geojson', data: EMPTY })
  map.addSource('checkpoints', { type: 'geojson', data: EMPTY })
  map.addLayer(
    {
      id: 'routes-other',
      type: 'line',
      source: 'routes',
      layout: round,
      paint: { 'line-color': LEVEL_COLOR, 'line-width': 4, 'line-opacity': 0.6 },
    },
    firstLabel,
  )
  map.addLayer(
    {
      id: 'route-casing',
      type: 'line',
      source: 'routes',
      layout: round,
      paint: { 'line-color': '#063d4a', 'line-width': 10 },
    },
    firstLabel,
  )
  map.addLayer(
    {
      id: 'route-selected',
      type: 'line',
      source: 'routes',
      layout: { 'line-join': 'round' },
      paint: { 'line-color': LEVEL_COLOR, 'line-width': 6 },
    },
    firstLabel,
  )
  map.addLayer({
    id: 'routes-hit',
    type: 'line',
    source: 'routes',
    paint: { 'line-width': 22, 'line-opacity': 0 },
  })
  map.addLayer({
    id: 'checkpoints-other',
    type: 'circle',
    source: 'checkpoints',
    paint: { 'circle-color': LEVEL_COLOR, 'circle-radius': 3, 'circle-opacity': 0.8 },
  })
  map.addLayer({
    id: 'checkpoints-selected',
    type: 'circle',
    source: 'checkpoints',
    paint: {
      'circle-color': LEVEL_COLOR,
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 3, 3.5, 6, 6, 10, 9],
      'circle-stroke-color': '#fff',
      'circle-stroke-width': 2,
    },
  })
}

function endMarker(role: 'Start' | 'End', place: string, { lon, lat }: Checkpoint): Marker {
  const element = document.createElement('div')
  element.className = `trip-end ${role.toLowerCase()}`
  const label = document.createElement('p')
  const tag = document.createElement('b')
  tag.textContent = role
  const name = document.createElement('span')
  name.textContent = place.split(',')[0]
  label.append(tag, name)
  element.append(label)
  // The dot at the top of the element sits on the place itself.
  return new Marker({ element, anchor: 'top', offset: [0, -10] }).setLngLat([lon, lat])
}

function checkpointCard(checkpoint: Checkpoint, timeZone: string): HTMLElement {
  const card = document.createElement('div')
  card.className = 'card'
  const line = (tag: string, text: string) => {
    const element = document.createElement(tag)
    element.textContent = text
    card.append(element)
    return element
  }
  const level = LEVELS[checkpoint.level]
  line('strong', `${level.name} risk`).style.setProperty('--level', level.color)
  line('p', describeCause(checkpoint))
  line('p', `Mile ${Math.round(checkpoint.mile)}, ETA ${clock(checkpoint.eta, timeZone)}`)
  line(
    'p',
    `Wind ${checkpoint.wind_mph.toFixed(0)} mph, gusts ${checkpoint.gust_mph.toFixed(0)}. ` +
      `Rain ${checkpoint.rain_in_hr.toFixed(2)}, snow ${checkpoint.snow_in_hr.toFixed(1)} in/hr.`,
  )
  return card
}
