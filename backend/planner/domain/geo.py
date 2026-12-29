"""Geometry helpers. Points are (lat, lon) tuples and distances are miles."""

from bisect import bisect_left
from collections.abc import Iterable, Sequence
from itertools import pairwise
from math import asin, cos, radians, sin, sqrt

Point = tuple[float, float]

EARTH_RADIUS_MILES = 3958.8
MILES_PER_DEGREE = 69.0


def haversine(a: Point, b: Point) -> float:
    lat1, lat2 = radians(a[0]), radians(b[0])
    h = (
        sin((lat2 - lat1) / 2) ** 2
        + cos(lat1) * cos(lat2) * sin(radians(b[1] - a[1]) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * asin(min(1, sqrt(h)))


def cumulative_miles(points: Sequence[Point]) -> list[float]:
    total, out = 0.0, [0.0]
    for a, b in pairwise(points):
        total += haversine(a, b)
        out.append(total)
    return out


def interpolate(x: float, xs: Sequence[float], ys: Sequence[float]) -> float:
    """Piecewise-linear lookup, clamped at both ends. xs must be ascending."""
    i = bisect_left(xs, x)
    if i == 0:
        return ys[0]
    if i == len(xs):
        return ys[-1]
    span = xs[i] - xs[i - 1]
    return ys[i - 1] + (ys[i] - ys[i - 1]) * ((x - xs[i - 1]) / span if span else 0)


def point_at(mile: float, points: Sequence[Point], miles: Sequence[float]) -> Point:
    i = min(max(bisect_left(miles, mile), 1), len(points) - 1)
    span = miles[i] - miles[i - 1]
    t = min(max((mile - miles[i - 1]) / span, 0), 1) if span else 0
    a, b = points[i - 1], points[i]
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def slice_path(
    start: float, end: float, points: Sequence[Point], miles: Sequence[float]
) -> list[Point]:
    """The part of a path between two mile marks, with exact end points."""
    inner = points[bisect_left(miles, start) : bisect_left(miles, end)]
    return [point_at(start, points, miles), *inner, point_at(end, points, miles)]


def simplify(points: Sequence[Point], tolerance_deg: float = 0.0004) -> list[Point]:
    """Douglas-Peucker, iterative. The default tolerance is about 40 m."""
    if len(points) < 3:
        return list(points)
    scale = cos(radians(points[0][0]))
    keep = {0, len(points) - 1}
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        ay, ax = points[first][0], points[first][1] * scale
        dy, dx = points[last][0] - ay, points[last][1] * scale - ax
        length_sq = dx * dx + dy * dy
        worst, worst_i = tolerance_deg**2, None
        for i in range(first + 1, last):
            py, px = points[i][0] - ay, points[i][1] * scale - ax
            t = min(max((px * dx + py * dy) / length_sq, 0), 1) if length_sq else 0
            d = (px - t * dx) ** 2 + (py - t * dy) ** 2
            if d > worst:
                worst, worst_i = d, i
        if worst_i is not None:
            keep.add(worst_i)
            stack += [(first, worst_i), (worst_i, last)]
    return [points[i] for i in sorted(keep)]


def decode_polyline(encoded: str, precision: int) -> list[Point]:
    factor, index, lat, lon = 10.0**precision, 0, 0, 0
    points = []
    while index < len(encoded):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        points.append((lat / factor, lon / factor))
    return points


def corridor_nodes(points: Iterable[Point], radius_miles: float, step: float) -> list[Point]:
    """Nodes of a regular lat/lon grid that lie within a radius of any point."""
    nodes = set()
    for lat, lon in points:
        lat_reach = radius_miles / MILES_PER_DEGREE
        lon_reach = lat_reach / cos(radians(lat))
        for row in range(int((lat - lat_reach) // step), int((lat + lat_reach) // step) + 2):
            for col in range(int((lon - lon_reach) // step), int((lon + lon_reach) // step) + 2):
                if haversine((lat, lon), (row * step, col * step)) <= radius_miles:
                    nodes.add((row, col))
    return [(round(r * step, 4), round(c * step, 4)) for r, c in sorted(nodes)]
