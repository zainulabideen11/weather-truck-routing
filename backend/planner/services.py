"""Use cases: plan a trip, and build the corridor heatmap."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from .clients import routing, weather
from .domain import geo, scoring
from .domain.risk import Level, assess, severities
from .domain.route import Route

SLIDER_HOURS = 48
MAX_LEAD_DAYS = 11  # a coast-to-coast trip still ends inside the forecast

# Open-Meteo allows 600 locations a minute. The two limits keep one plan under that.
MAX_CHECKPOINT_CELLS = 200
CHECKPOINT_GRID_STEPS = (0.05, 0.1, 0.2, 0.3, 0.5)
MAX_HEATMAP_NODES = 300
HEATMAP_GRID_STEPS = (0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5, 0.6, 0.8, 1.0, 1.5)
HEATMAP_RADIUS_MILES = 35
CORRIDOR_SPACING_MILES = 10


class InvalidTrip(Exception):
    """The trip can't be planned. The message is for the user."""


@dataclass(frozen=True)
class TripRequest:
    origin: geo.Point
    destination: geo.Point
    departure: datetime  # naive: wall-clock time at the origin
    load_lb: float
    interval_miles: int


def plan_trip(trip: TripRequest) -> dict:
    if geo.haversine(trip.origin, trip.destination) < 1:
        raise InvalidTrip("The origin and destination are the same place.")
    with ThreadPoolExecutor(max_workers=2) as pool:
        origin_tz, destination_tz = pool.map(weather.time_zone, (trip.origin, trip.destination))
    departure = trip.departure.replace(tzinfo=ZoneInfo(origin_tz)).astimezone(UTC)
    _check_departure(departure)

    options = routing.find_routes(trip.origin, trip.destination, trip.load_lb)
    routes = options.routes
    assessed = _assess_routes(routes, departure, trip)
    scores = [scoring.score(items, route.duration) for route, items in zip(routes, assessed)]
    order = scoring.rank(scores)
    best = order[0]

    return {
        "departure": _iso(departure),
        "origin_tz": origin_tz,
        "destination_tz": destination_tz,
        "load_lb": trip.load_lb,
        "interval_miles": trip.interval_miles,
        "for_trucks": options.for_trucks,
        "recommended_id": None if scores[best].blocked else best,
        "reason": scoring.explain(scores, order),
        "routes": [
            _route_json(i, routes[i], assessed[i], scores[i], order.index(i) + 1, departure)
            for i in range(len(routes))
        ],
        "corridor": _corridor(routes),
    }


def _check_departure(departure: datetime) -> None:
    now = datetime.now(UTC)
    if departure < now - timedelta(hours=1):
        raise InvalidTrip("The departure time has passed at the origin.")
    if departure > now + timedelta(days=MAX_LEAD_DAYS):
        raise InvalidTrip(f"Forecasts only cover departures in the next {MAX_LEAD_DAYS} days.")


def _assess_routes(
    routes: list[Route], departure: datetime, trip: TripRequest
) -> list[list[scoring.AssessedCheckpoint]]:
    checkpoints = [
        scoring.build_checkpoints(route, departure, trip.interval_miles) for route in routes
    ]
    points = [c.point for items in checkpoints for c in items]
    step = next(
        (s for s in CHECKPOINT_GRID_STEPS
         if len({weather.snap(p, s) for p in points}) <= MAX_CHECKPOINT_CELLS),
        CHECKPOINT_GRID_STEPS[-1],
    )
    # The window is a whole number of days, so a small change of plan reuses the cache.
    longest = max(route.duration for route in routes)
    end = departure + timedelta(days=int(longest // 86400) + 1)
    forecasts = weather.forecasts({weather.snap(p, step) for p in points}, departure, end)

    def assess_checkpoint(checkpoint: scoring.Checkpoint) -> scoring.AssessedCheckpoint:
        conditions = forecasts[weather.snap(checkpoint.point, step)].at(checkpoint.eta)
        return scoring.AssessedCheckpoint(checkpoint, conditions, assess(conditions, trip.load_lb))

    return [[assess_checkpoint(c) for c in items] for items in checkpoints]


def _corridor(routes: list[Route]) -> list[list[float]]:
    """Points every few miles on all routes, without near-duplicates."""
    cells = {}
    for route in routes:
        for i in range(int(route.distance // CORRIDOR_SPACING_MILES) + 1):
            lat, lon = route.position(i * CORRIDOR_SPACING_MILES)
            cells.setdefault((round(lat, 1), round(lon, 1)), [round(lat, 3), round(lon, 3)])
        lat, lon = route.points[-1]
        cells.setdefault((round(lat, 1), round(lon, 1)), [round(lat, 3), round(lon, 3)])
    return list(cells.values())


def build_heatmap(corridor: list[geo.Point], start: datetime, load_lb: float) -> dict:
    """Severity on a grid around the routes, for each hour from 0 to 48."""
    for step in HEATMAP_GRID_STEPS:
        # Reach one cell past the edge, so the client can interpolate up to it.
        radius = HEATMAP_RADIUS_MILES + step * geo.MILES_PER_DEGREE
        nodes = geo.corridor_nodes(corridor, radius, step)
        if len(nodes) <= MAX_HEATMAP_NODES:
            break
    else:
        raise InvalidTrip("This trip is too long for the weather map.")

    end = start + timedelta(hours=SLIDER_HOURS)
    forecasts = weather.forecasts(set(nodes), start, end)
    layers: dict[str, list[list[float]]] = {"risk": [], "wind": [], "rain": [], "snow": []}
    for hour in range(SLIDER_HOURS + 1):
        moment = start + timedelta(hours=hour)
        values = [severities(forecasts[node].at(moment), load_lb) for node in nodes]
        for name, series in layers.items():
            series.append([round(v[name], 2) for v in values])
    return {
        "start": _iso(start),
        "step": step,
        "radius_miles": HEATMAP_RADIUS_MILES,
        "nodes": nodes,
        "layers": layers,
    }


def _route_json(
    route_id: int,
    route: Route,
    items: list[scoring.AssessedCheckpoint],
    score: scoring.RouteScore,
    rank: int,
    departure: datetime,
) -> dict:
    return {
        "id": route_id,
        "name": route.name,
        "rank": rank,
        "distance_miles": round(route.distance, 1),
        "duration_seconds": round(route.duration),
        "arrival": _iso(departure + timedelta(seconds=route.duration)),
        "blocked": score.blocked,
        "average_risk": round(score.average_risk, 2),
        "miles_by_level": [round(score.miles_by_level[level], 1) for level in Level],
        "checkpoints": [_checkpoint_json(item) for item in items],
        "segments": _segments(route, items),
    }


def _checkpoint_json(item: scoring.AssessedCheckpoint) -> dict:
    checkpoint, conditions, assessment = item.checkpoint, item.weather, item.assessment
    return {
        "mile": round(checkpoint.mile, 1),
        "lat": round(checkpoint.point[0], 5),
        "lon": round(checkpoint.point[1], 5),
        "eta": _iso(checkpoint.eta),
        "level": assessment.level,
        "cause": assessment.cause,
        "load_adjusted": assessment.load_adjusted,
        "wind_mph": round(conditions.wind_mph, 1),
        "gust_mph": round(conditions.gust_mph, 1),
        "rain_in_hr": round(conditions.rain_in_hr, 2),
        "snow_in_hr": round(conditions.snow_in_hr, 2),
    }


def _segments(route: Route, items: list[scoring.AssessedCheckpoint]) -> list[dict]:
    """The route line as [lon, lat] pieces, one per run of equal risk."""
    runs: list[list] = []
    for item in items:
        level, checkpoint = item.assessment.level, item.checkpoint
        if runs and runs[-1][0] == level:
            runs[-1][2] = checkpoint.to_mile
        else:
            runs.append([level, checkpoint.from_mile, checkpoint.to_mile])
    return [
        {
            "level": level,
            "coordinates": [
                [round(lon, 5), round(lat, 5)]
                for lat, lon in geo.simplify(
                    geo.slice_path(start, end, route.points, route.miles)
                )
            ],
        }
        for level, start, end in runs
    ]


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
