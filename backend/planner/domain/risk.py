"""Weather risk rules from the brief. Pure functions, no I/O.

The brief's bands leave small gaps (34 to 35 mph) and shared edges (0.25 in/hr).
Bands are treated as continuous, and a value on a shared edge takes the higher
level. The exceptions are the No Travel limits for rain and snow, which the brief
writes as strictly greater than (>1.00 and >3.0).
"""

from dataclasses import dataclass
from enum import IntEnum


class Level(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4


# Lower bounds of Moderate, High, Severe and No Travel.
WIND_MPH = (25, 35, 45, 55)
RAIN_IN_HR = (0.10, 0.25, 0.50, 1.00)
SNOW_IN_HR = (0.5, 1.0, 2.0, 3.0)

SEVERE_WIND_MAX_LOAD_LB = 30_000  # heavier loads: Severe wind becomes No Travel
HIGH_WIND_MAX_LOAD_LB = 40_000  # heavier loads: High wind becomes Severe


@dataclass(frozen=True)
class Weather:
    wind_mph: float
    gust_mph: float
    rain_in_hr: float
    snow_in_hr: float


@dataclass(frozen=True)
class Assessment:
    level: Level
    cause: str  # "wind", "rain" or "snow"
    load_adjusted: bool  # the load rule raised the wind level


def wind_base_level(mph: float) -> Level:
    return Level(sum(mph >= bound for bound in WIND_MPH))


def wind_level(mph: float, load_lb: float) -> Level:
    level = wind_base_level(mph)
    if level == Level.SEVERE and load_lb > SEVERE_WIND_MAX_LOAD_LB:
        return Level.NO_TRAVEL
    if level == Level.HIGH and load_lb > HIGH_WIND_MAX_LOAD_LB:
        return Level.SEVERE
    return level


def _precipitation_level(rate: float, bounds: tuple) -> Level:
    if rate > bounds[3]:
        return Level.NO_TRAVEL
    return Level(sum(rate >= bound for bound in bounds[:3]))


def rain_level(rate: float) -> Level:
    return _precipitation_level(rate, RAIN_IN_HR)


def snow_level(rate: float) -> Level:
    return _precipitation_level(rate, SNOW_IN_HR)


def assess(weather: Weather, load_lb: float) -> Assessment:
    """Overall risk is the worst of the three conditions."""
    levels = {
        "wind": wind_level(weather.wind_mph, load_lb),
        "rain": rain_level(weather.rain_in_hr),
        "snow": snow_level(weather.snow_in_hr),
    }
    cause = max(levels, key=levels.get)
    return Assessment(
        level=levels[cause],
        cause=cause,
        load_adjusted=cause == "wind" and levels["wind"] > wind_base_level(weather.wind_mph),
    )


def _severity(value: float, bounds: tuple, level: Level) -> float:
    """Level plus the position inside the value's band, so heatmaps shade smoothly.

    The integer part always equals the level.
    """
    if level == Level.NO_TRAVEL:
        return float(level)
    edges = (0, *bounds)
    band = sum(value >= bound for bound in bounds[:3])
    position = (value - edges[band]) / (edges[band + 1] - edges[band])
    return level + min(max(position, 0), 0.99)


def severities(weather: Weather, load_lb: float) -> dict[str, float]:
    layers = {
        "wind": _severity(weather.wind_mph, WIND_MPH, wind_level(weather.wind_mph, load_lb)),
        "rain": _severity(weather.rain_in_hr, RAIN_IN_HR, rain_level(weather.rain_in_hr)),
        "snow": _severity(weather.snow_in_hr, SNOW_IN_HR, snow_level(weather.snow_in_hr)),
    }
    return {"risk": max(layers.values()), **layers}
