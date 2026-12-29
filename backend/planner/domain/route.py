"""A drivable route, and the filter that picks distinct options."""

from dataclasses import dataclass
from functools import cached_property
from math import cos, floor, radians

from .geo import Point, interpolate, point_at


@dataclass(frozen=True)
class Route:
    points: list[Point]
    miles: list[float]  # cumulative road miles at each point
    # Elapsed driving time at known mile marks (one pair per maneuver).
    time_miles: list[float]
    time_seconds: list[float]
    road_miles: dict[str, float]  # highway name -> miles driven on it

    @property
    def distance(self) -> float:
        return self.miles[-1]

    @property
    def duration(self) -> float:
        return self.time_seconds[-1]

    @property
    def name(self) -> str:
        top = sorted(self.road_miles, key=self.road_miles.get, reverse=True)[:2]
        return " / ".join(top) or "Local roads"

    def seconds_at(self, mile: float) -> float:
        return interpolate(mile, self.time_miles, self.time_seconds)

    def position(self, mile: float) -> Point:
        return point_at(mile, self.points, self.miles)

    @cached_property
    def _cells(self) -> list[tuple[int, int]]:
        """The ~3 mile grid cell the route is in at every whole mile."""
        cells = []
        for mile in range(int(self.distance) + 1):
            lat, lon = self.position(mile)
            cells.append((floor(lat / 0.045), floor(lon * cos(radians(lat)) / 0.045)))
        return cells

    def overlap(self, other: "Route") -> float:
        """Share of this route's miles that follow the other route."""
        shared = set(other._cells)
        return sum(cell in shared for cell in self._cells) / len(self._cells)

    def backtrack_miles(self) -> int:
        """Miles spent in a cell first visited 12+ miles earlier (out-and-back spurs)."""
        first_seen, count = {}, 0
        for mile, cell in enumerate(self._cells):
            if mile - first_seen.setdefault(cell, mile) >= 12:
                count += 1
        return count


MAX_TIME_RATIO = 1.4


def pick_distinct(candidates: list[Route], count: int = 3) -> list[Route]:
    """The fastest route, then the fastest ones that differ meaningfully from it.

    The overlap limit is relaxed only if the strict one leaves too few options.
    """
    if not candidates:
        return []
    ordered = sorted(candidates, key=lambda r: r.duration)
    chosen = [ordered[0]]
    limit = ordered[0].duration * MAX_TIME_RATIO
    usable = [
        r
        for r in ordered[1:]
        if r.duration <= limit and r.backtrack_miles() <= max(4, r.distance * 0.02)
    ]
    for max_overlap in (0.6, 0.8, 0.92):
        for route in usable:
            if len(chosen) == count:
                return sorted(chosen, key=lambda r: r.duration)
            if route not in chosen and all(route.overlap(c) <= max_overlap for c in chosen):
                chosen.append(route)
    return sorted(chosen, key=lambda r: r.duration)
