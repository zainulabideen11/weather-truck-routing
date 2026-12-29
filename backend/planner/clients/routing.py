"""Three truck routes from Valhalla, with OSRM as a guide on long trips.

Valhalla's truck profile respects height, weight and truck access, and uses truck
speeds. Its public server has two limits that shape this module:

* It seldom returns two alternates. Missing options are made by routing through a
  via-point: an offset from the direct line on short trips, a freight hub on long ones.
* It rejects requests over 1,500 km. A long trip is first traced on OSRM (no limit),
  then cut into legs that Valhalla routes for a truck and that are joined again.

If Valhalla is down, the OSRM routes are returned as they are, marked as car routes.
"""

import hashlib
import json
import logging
import re
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from math import cos, radians

from django.conf import settings
from django.core.cache import cache

from planner.domain.geo import (
    Point,
    cumulative_miles,
    decode_polyline,
    haversine,
)
from planner.domain.route import Route, pick_distinct

from .http import UpstreamError, fetch_json
from .hubs import FREIGHT_HUBS

logger = logging.getLogger(__name__)

OPTIONS = 3
SINGLE_REQUEST_MILES = 750  # straight line; leaves room for detours under 1,500 km
LEG_MILES = 750  # road miles per leg of a long trip
OFFSETS = (-0.2, -0.1, 0.1, 0.2)  # sideways, as a share of the straight-line distance
EMPTY_TRUCK_LB = 33_000
LB_PER_METRIC_TON = 2204.62
METERS_PER_MILE = 1609.344
_CACHE_SECONDS = 24 * 3600


@dataclass(frozen=True)
class RouteOptions:
    routes: list[Route]  # fastest first
    for_trucks: bool  # False when only car routes were available


def find_routes(origin: Point, destination: Point, load_lb: float) -> RouteOptions:
    """Up to three distinct routes."""
    is_short = haversine(origin, destination) <= SINGLE_REQUEST_MILES
    try:
        if is_short:
            routes = _short_trip(origin, destination, load_lb)
        else:
            routes = _long_trip(origin, destination, load_lb)
    except UpstreamError as error:
        logger.warning("Truck routing unavailable, using car routes: %s", error)
        routes = pick_distinct(_car_routes(origin, destination), OPTIONS)
        for_trucks = False
    else:
        for_trucks = True
    if not routes:
        raise UpstreamError("No route was found between these places.")
    return RouteOptions(routes, for_trucks)


def _short_trip(origin: Point, destination: Point, load_lb: float) -> list[Route]:
    ends = [_location(origin), _location(destination)]
    candidates = _valhalla(ends, load_lb, alternates=OPTIONS - 1)
    chosen = pick_distinct(candidates, OPTIONS)
    if not candidates or len(chosen) == OPTIONS:
        return chosen

    def detour(offset: float) -> list[Route]:
        via = _location(_offset_midpoint(origin, destination, offset))
        # "through" forbids a U-turn there; the filter snaps it to a major road.
        via |= {"type": "through", "search_filter": {"min_road_class": "primary"}}
        return _valhalla([ends[0], via, ends[1]], load_lb)

    for routes in _run_all([partial(detour, offset) for offset in OFFSETS], optional=True):
        candidates += routes or []
    return pick_distinct(candidates, OPTIONS)


def _long_trip(origin: Point, destination: Point, load_lb: float) -> list[Route]:
    guides = pick_distinct(_car_routes(origin, destination, detailed=False), OPTIONS)
    split = [_split(guide) for guide in guides]
    legs = iter(_run_all([partial(_valhalla, leg, load_lb) for route in split for leg in route]))
    routes = []
    for route in split:
        found = [next(legs) for _ in route]
        if all(found):  # usable only if every leg has a truck route
            routes.append(_join([leg[0] for leg in found]))
    if guides and not routes:
        raise UpstreamError("No truck route was found between these places.")
    return sorted(routes, key=lambda r: r.duration)


def _car_routes(origin: Point, destination: Point, detailed: bool = True) -> list[Route]:
    """OSRM candidates: the direct route, and one through each via-point.

    Without detail the geometry is simplified, which is enough for a guide and much faster.
    """
    if haversine(origin, destination) <= SINGLE_REQUEST_MILES:
        vias = [_offset_midpoint(origin, destination, offset) for offset in OFFSETS]
    else:
        vias = _hubs_between(origin, destination)
    paths = [[origin, destination], *([origin, via, destination] for via in vias)]
    routes = _run_all([partial(_osrm, path, detailed) for path in paths])
    return [route for route in routes if route]


def _run_all(calls: list, optional: bool = False) -> list:
    """Run calls in parallel. A failed one gives None; if all fail, raise unless optional."""

    def attempt(call):
        try:
            return call(), None
        except UpstreamError as error:
            return None, error

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(attempt, calls))
    errors = [error for _, error in outcomes if error]
    if len(errors) == len(outcomes) and not optional:
        raise errors[0]
    return [result for result, _ in outcomes]


def _offset_midpoint(a: Point, b: Point, offset: float) -> Point:
    """The midpoint of a-b, moved sideways by a share of the distance."""
    lat, lon = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    scale = cos(radians(lat))
    return (lat - offset * (b[1] - a[1]) * scale, lon + offset * (b[0] - a[0]) / scale)


def _hubs_between(a: Point, b: Point, limit: int = 5) -> list[Point]:
    """Hubs that add little distance, spread out so they lead to different corridors."""
    direct = haversine(a, b)
    scored = sorted(
        (haversine(a, hub) + haversine(hub, b), hub)
        for hub in FREIGHT_HUBS.values()
        if min(haversine(a, hub), haversine(hub, b)) > direct * 0.2
    )
    chosen: list[Point] = []
    for total, hub in scored:
        if total > direct * 1.25 or len(chosen) == limit:
            break
        if all(haversine(hub, other) > direct * 0.1 for other in chosen):
            chosen.append(hub)
    return chosen


def _split(guide: Route) -> list[list[dict]]:
    """Cut a guide route into legs of about LEG_MILES for separate requests."""
    count = int(guide.distance // LEG_MILES) + 1
    # Cut at existing vertices: they lie exactly on the road, on the correct side.
    cuts = [bisect_left(guide.miles, guide.distance * i / count) for i in range(1, count)]
    stops = [_location(guide.points[i]) for i in (0, *cuts, -1)]
    return [[a, b] for a, b in zip(stops, stops[1:])]


def _join(legs: list[Route]) -> Route:
    points, miles, time_miles, time_seconds = [], [], [], []
    roads: dict[str, float] = {}
    distance = seconds = 0.0
    for leg in legs:
        points += leg.points
        miles += [distance + m for m in leg.miles]
        time_miles += [distance + m for m in leg.time_miles]
        time_seconds += [seconds + s for s in leg.time_seconds]
        for road, length in leg.road_miles.items():
            roads[road] = roads.get(road, 0) + length
        distance += leg.distance
        seconds += leg.duration
    return Route(points, miles, time_miles, time_seconds, roads)


def _location(point: Point) -> dict:
    return {"lat": round(point[0], 6), "lon": round(point[1], 6)}


def _cached(prefix: str, request: object, load):
    key = prefix + hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    if (hit := cache.get(key)) is None:
        hit = load()
        if hit:
            cache.set(key, hit, _CACHE_SECONDS)
    return hit


def _valhalla(locations: list[dict], load_lb: float, alternates: int = 0) -> list[Route]:
    weight = round((EMPTY_TRUCK_LB + load_lb) / LB_PER_METRIC_TON, 1)
    body = {
        "locations": locations,
        "costing": "truck",
        "costing_options": {"truck": {"weight": weight}},
        "units": "miles",
        "alternates": alternates,
    }

    def load() -> list[Route]:
        data = fetch_json("routing", "POST", f"{settings.VALHALLA_URL}/route", json=body)
        if data is None:
            return []
        trips = [data["trip"], *(alt["trip"] for alt in data.get("alternates", []))]
        return [_join([_parse_leg(leg) for leg in trip["legs"]]) for trip in trips]

    return _cached("valhalla:", body, load)


def _parse_leg(leg: dict) -> Route:
    points = decode_polyline(leg["shape"], 6)
    miles = _scaled(cumulative_miles(points), leg["summary"]["length"])
    time_miles, time_seconds, elapsed = [0.0], [0.0], 0.0
    roads: dict[str, float] = {}
    for maneuver in leg["maneuvers"]:
        elapsed += maneuver["time"]
        time_miles.append(miles[maneuver["end_shape_index"]])
        time_seconds.append(elapsed)
        if road := _highway(maneuver.get("street_names", [])):
            roads[road] = roads.get(road, 0) + maneuver["length"]
    return Route(points, miles, time_miles, time_seconds, roads)


def _highway(names: list[str]) -> str | None:
    """The first numbered highway, e.g. "I 80 West" -> "I-80"."""
    for name in names:
        if match := re.match(r"^(I|US|[A-Z]{2}) (\d+)\b", name):
            return f"{match[1]}-{match[2]}"
    return None


def _scaled(miles: list[float], total: float) -> list[float]:
    """Match summed geometry to the length the router reported."""
    factor = total / miles[-1] if miles[-1] else 1
    return [m * factor for m in miles]


def _osrm(points: list[Point], detailed: bool) -> Route | None:
    path = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in points)

    def load() -> Route | None:
        data = fetch_json(
            "routing",
            "GET",
            f"{settings.OSRM_URL}/route/v1/driving/{path}",
            params={
                "overview": "full" if detailed else "simplified",
                "geometries": "polyline6",
                "steps": "true" if detailed else "false",
            },
        )
        if not data or not data.get("routes"):
            return None
        return _parse_osrm(data["routes"][0])

    return _cached("osrm:", [path, detailed], load)


def _parse_osrm(route: dict) -> Route:
    points = decode_polyline(route["geometry"], 6)
    miles = _scaled(cumulative_miles(points), route["distance"] / METERS_PER_MILE)
    if not any(leg["steps"] for leg in route["legs"]):
        return Route(points, miles, [0.0, miles[-1]], [0.0, route["duration"]], {})
    time_miles, time_seconds = [0.0], [0.0]
    roads: dict[str, float] = {}
    for step in (step for leg in route["legs"] for step in leg["steps"]):
        length = step["distance"] / METERS_PER_MILE
        time_miles.append(time_miles[-1] + length)
        time_seconds.append(time_seconds[-1] + step["duration"])
        if road := _highway(step.get("ref", "").split("; ")):
            roads[road] = roads.get(road, 0) + length
    return Route(points, miles, time_miles, time_seconds, roads)
