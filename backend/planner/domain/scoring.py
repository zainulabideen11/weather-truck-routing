"""Checkpoints along a route, risk totals and the recommendation."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from .geo import Point
from .risk import Assessment, Level, Weather
from .route import Route


@dataclass(frozen=True)
class Checkpoint:
    mile: float
    # The stretch this checkpoint speaks for: halfway to each neighbour.
    from_mile: float
    to_mile: float
    point: Point
    eta: datetime

    @property
    def stretch(self) -> float:
        return self.to_mile - self.from_mile


@dataclass(frozen=True)
class AssessedCheckpoint:
    checkpoint: Checkpoint
    weather: Weather
    assessment: Assessment


@dataclass(frozen=True)
class RouteScore:
    miles_by_level: dict[Level, float]
    average_risk: float  # mile-weighted mean of the levels, 0 (Low) to 4 (No Travel)
    duration: float

    @property
    def blocked(self) -> bool:
        return self.miles_by_level[Level.NO_TRAVEL] > 0

    @property
    def sort_key(self) -> tuple:
        """The brief's preference order, with No Travel miles ahead of everything.

        Average risk is compared to one decimal, so that a negligible difference
        in weather doesn't outrank hours of driving.
        """
        return (
            round(self.miles_by_level[Level.NO_TRAVEL], 1),
            round(self.miles_by_level[Level.SEVERE], 1),
            round(self.miles_by_level[Level.HIGH], 1),
            round(self.average_risk, 1),
            self.duration,
        )


def build_checkpoints(route: Route, departure: datetime, interval: float) -> list[Checkpoint]:
    """Start, every interval, and the destination."""
    marks = [i * interval for i in range(int(route.distance // interval) + 1)]
    if route.distance - marks[-1] < 1 and len(marks) > 1:
        marks.pop()  # don't put two checkpoints within a mile at the end
    marks.append(route.distance)
    edges = [0.0, *((a + b) / 2 for a, b in zip(marks, marks[1:])), route.distance]
    return [
        Checkpoint(
            mile=mile,
            from_mile=edges[i],
            to_mile=edges[i + 1],
            point=route.position(mile),
            eta=departure + timedelta(seconds=route.seconds_at(mile)),
        )
        for i, mile in enumerate(marks)
    ]


def score(checkpoints: list[AssessedCheckpoint], duration: float) -> RouteScore:
    miles = dict.fromkeys(Level, 0.0)
    for item in checkpoints:
        miles[item.assessment.level] += item.checkpoint.stretch
    total = sum(miles.values())
    average = sum(level * m for level, m in miles.items()) / total if total else 0.0
    return RouteScore(miles, average, duration)


def rank(scores: list[RouteScore]) -> list[int]:
    """Indexes of the routes, best first."""
    return sorted(range(len(scores)), key=lambda i: scores[i].sort_key)


_ADVANTAGES = (
    "fewer No Travel miles",
    "fewer Severe miles",
    "fewer High-risk miles",
    "lower average risk",
)


def explain(scores: list[RouteScore], order: list[int]) -> str:
    """Why the winner won, measured against the route a driver would otherwise take."""
    best = scores[order[0]]
    if best.blocked:
        return (
            "Every route crosses No Travel conditions at the time you would arrive. "
            "Change the departure time."
        )
    if len(order) == 1:
        return "It is the only route available for this trip."
    fastest = min(scores, key=lambda s: s.duration)
    if best.duration > fastest.duration:
        minutes = max(1, round((best.duration - fastest.duration) / 60))
        advantage = _edge(best, fastest)
        return f"It takes {minutes} min longer than the fastest route but has {advantage}."
    if advantage := _edge(best, scores[order[1]]):
        return f"It is the fastest route and has {advantage} than the next best."
    return "It is the fastest route, and no other route has lower weather risk."


def _edge(best: RouteScore, other: RouteScore) -> str | None:
    """The first weather criterion on which the best route beats the other."""
    for advantage, a, b in zip(_ADVANTAGES, best.sort_key, other.sort_key):
        if a != b:
            return advantage
    return None
