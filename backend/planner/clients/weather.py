"""Hourly forecasts from Open-Meteo.

Open-Meteo bills every location as one call (600 a minute on the free tier), so
points are snapped to a grid, de-duplicated and cached per grid cell.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import ceil

from django.conf import settings
from django.core.cache import cache

from planner.domain.geo import Point, interpolate
from planner.domain.risk import Weather

from .http import UpstreamError, fetch_json

FORECAST_DAYS = 16  # the furthest ahead Open-Meteo goes
_BATCH = 100
_CACHE_SECONDS = 30 * 60
_VARIABLES = ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall")


@dataclass(frozen=True)
class HourlyForecast:
    start: datetime  # the first hour, UTC
    wind: list[float]
    gust: list[float]
    rain: list[float]
    snow: list[float]

    def at(self, moment: datetime) -> Weather:
        """Weather at a moment.

        Wind values are instantaneous, so they are interpolated. Rain and snow
        values are totals for the hour *ending* at their timestamp, so the rate at
        14:20 is the value stamped 15:00.
        """
        hours = (moment - self.start).total_seconds() / 3600
        index = range(len(self.wind))
        ending = min(max(ceil(hours), 0), len(self.rain) - 1)
        return Weather(
            wind_mph=interpolate(hours, index, self.wind),
            gust_mph=interpolate(hours, index, self.gust),
            rain_in_hr=self.rain[ending],
            snow_in_hr=self.snow[ending],
        )


def snap(point: Point, step: float) -> Point:
    return (round(round(point[0] / step) * step, 4), round(round(point[1] / step) * step, 4))


def forecasts(points: set[Point], start: datetime, end: datetime) -> dict[Point, HourlyForecast]:
    """Hourly forecasts covering start to end for each point."""
    first = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    last = end.astimezone(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    window = (f"{first:%Y-%m-%dT%H:%M}", f"{last:%Y-%m-%dT%H:%M}")

    keys = {f"wx:{lat}:{lon}:{window[0]}:{window[1]}": (lat, lon) for lat, lon in points}
    cached = cache.get_many(keys)
    found = {keys[key]: value for key, value in cached.items()}

    missing = sorted(points - found.keys())
    batches = [missing[i : i + _BATCH] for i in range(0, len(missing), _BATCH)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for batch, result in zip(batches, pool.map(lambda b: _fetch(b, first, window), batches)):
            found.update(zip(batch, result))
    cache.set_many({key: found[point] for key, point in keys.items()}, _CACHE_SECONDS)
    return found


def _fetch(batch: list[Point], first: datetime, window: tuple[str, str]) -> list[HourlyForecast]:
    data = fetch_json(
        "weather",
        "GET",
        f"{settings.OPEN_METEO_URL}/v1/forecast",
        params={
            "latitude": ",".join(str(p[0]) for p in batch),
            "longitude": ",".join(str(p[1]) for p in batch),
            "hourly": ",".join(_VARIABLES),
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "GMT",
            "start_hour": window[0],
            "end_hour": window[1],
        },
    )
    if data is None:
        raise UpstreamError("No weather forecast is available for this trip.")
    return [_parse(item["hourly"], first) for item in (data if isinstance(data, list) else [data])]


def _parse(hourly: dict, first: datetime) -> HourlyForecast:
    wind, gust, rain, showers, snow = (hourly[name] for name in _VARIABLES)
    # A gap must never be read as calm weather.
    if any(value is None for series in (wind, gust, rain, showers, snow) for value in series):
        raise UpstreamError("The forecast doesn't reach far enough. Pick an earlier departure.")
    return HourlyForecast(first, wind, gust, [a + b for a, b in zip(rain, showers)], snow)


def time_zone(point: Point) -> str:
    """IANA time zone name of a place."""
    lat, lon = snap(point, 0.01)
    key = f"tz:{lat}:{lon}"
    if hit := cache.get(key):
        return hit
    data = fetch_json(
        "weather",
        "GET",
        f"{settings.OPEN_METEO_URL}/v1/forecast",
        params={"latitude": lat, "longitude": lon, "timezone": "auto"},
    )
    if data is None:
        raise UpstreamError("Couldn't find the time zone of that place.")
    cache.set(key, data["timezone"], 24 * 3600)
    return data["timezone"]
