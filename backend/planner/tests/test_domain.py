from datetime import UTC, datetime, timedelta
from itertools import pairwise

from django.test import SimpleTestCase

from planner.domain import geo, scoring
from planner.domain.risk import Assessment, Level, Weather
from planner.domain.route import Route, pick_distinct

DEPARTURE = datetime(2026, 1, 5, 6, tzinfo=UTC)
CALM = Weather(0, 0, 0, 0)


def make_route(points, hours):
    miles = geo.cumulative_miles(points)
    return Route(points, miles, [0, miles[-1]], [0, hours * 3600], {})


def line(bulge, hours, steps=200):
    """An eastbound route that bows north by `bulge` degrees."""
    points = [
        (40 + bulge * (1 - (2 * i / steps - 1) ** 2), -100 + 5 * i / steps)
        for i in range(steps + 1)
    ]
    return make_route(points, hours)


class GeoTests(SimpleTestCase):
    def test_haversine_known_distance(self):
        chicago, denver = (41.8781, -87.6298), (39.7392, -104.9903)
        self.assertAlmostEqual(geo.haversine(chicago, denver), 919, delta=3)

    def test_decode_polyline(self):
        # The example from Google's format documentation.
        self.assertEqual(
            geo.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5),
            [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)],
        )

    def test_simplify_keeps_corners(self):
        path = [(0, 0), (0, 1), (0, 2), (1, 2)]
        self.assertEqual(geo.simplify(path), [(0, 0), (0, 2), (1, 2)])

    def test_corridor_nodes_stay_within_radius(self):
        nodes = geo.corridor_nodes([(40, -100)], 35, 0.25)
        self.assertIn((40, -100), nodes)
        self.assertTrue(all(geo.haversine((40, -100), n) <= 35.1 for n in nodes))


class CheckpointTests(SimpleTestCase):
    def test_spacing_ends_and_stretches(self):
        route = line(0, 4)
        for interval in (10, 25, 50):
            checkpoints = scoring.build_checkpoints(route, DEPARTURE, interval)
            self.assertEqual(checkpoints[0].mile, 0)
            self.assertEqual(checkpoints[1].mile, interval)
            self.assertEqual(checkpoints[-1].mile, route.distance)
            self.assertAlmostEqual(sum(c.stretch for c in checkpoints), route.distance)
            self.assertTrue(all(a.to_mile == b.from_mile for a, b in pairwise(checkpoints)))

    def test_eta_follows_the_speed_of_each_stretch(self):
        points = [(40, -100), (40, -98)]
        miles = [0.0, 100.0]
        # 50 miles in one hour, then 50 miles in two.
        route = Route(points, miles, [0, 50, 100], [0, 3600, 10800], {})
        etas = [c.eta - DEPARTURE for c in scoring.build_checkpoints(route, DEPARTURE, 25)]
        self.assertEqual([e / timedelta(hours=1) for e in etas], [0, 0.5, 1, 2, 3])


def make_score(no_travel=0.0, severe=0.0, high=0.0, average=0.0, hours=10.0):
    miles = dict.fromkeys(Level, 0.0) | {
        Level.NO_TRAVEL: no_travel, Level.SEVERE: severe, Level.HIGH: high,
    }
    return scoring.RouteScore(miles, average, hours * 3600)


class RankingTests(SimpleTestCase):
    def assertFirst(self, better, worse, reason):
        scores = [worse, better]
        order = scoring.rank(scores)
        self.assertEqual(order, [1, 0])
        self.assertIn(reason, scoring.explain(scores, order))

    def test_severe_miles_come_before_high_miles(self):
        self.assertFirst(make_score(high=300), make_score(severe=10), "Severe")

    def test_high_miles_come_before_average(self):
        self.assertFirst(make_score(high=10, average=2), make_score(high=20), "High")

    def test_average_comes_before_time(self):
        self.assertFirst(make_score(average=0.2, hours=12), make_score(average=0.5), "average")

    def test_time_decides_when_average_risk_is_nearly_equal(self):
        self.assertFirst(
            make_score(average=0.24, hours=9),
            make_score(average=0.21, hours=12),
            "the fastest route",
        )

    def test_a_no_travel_route_loses_to_any_open_route(self):
        self.assertFirst(make_score(severe=500, hours=30), make_score(no_travel=5), "No Travel")

    def test_explanation_compares_with_the_fastest_route_not_the_runner_up(self):
        scores = [make_score(hours=9), make_score(average=0.5, hours=8), make_score(hours=8.5)]
        self.assertEqual(
            scoring.explain(scores, scoring.rank(scores)),
            "It takes 30 min longer than the fastest route but has lower average risk.",
        )

    def test_nothing_is_recommended_when_all_are_blocked(self):
        scores = [make_score(no_travel=5), make_score(no_travel=9)]
        self.assertTrue(scores[scoring.rank(scores)[0]].blocked)
        self.assertIn("Change the departure time", scoring.explain(scores, scoring.rank(scores)))

    def test_score_weights_levels_by_miles(self):
        checkpoints = scoring.build_checkpoints(line(0, 4), DEPARTURE, 50)
        levels = [Level.SEVERE] + [Level.LOW] * (len(checkpoints) - 1)
        result = scoring.score(
            [
                scoring.AssessedCheckpoint(c, CALM, Assessment(level, "wind", False))
                for c, level in zip(checkpoints, levels)
            ],
            1,
        )
        self.assertAlmostEqual(result.miles_by_level[Level.SEVERE], 25)
        self.assertAlmostEqual(result.average_risk, 3 * 25 / checkpoints[-1].mile)


class PickDistinctTests(SimpleTestCase):
    def test_skips_near_duplicates_and_slow_routes(self):
        fastest, twin, north, south = line(0, 4), line(0.001, 4.1), line(0.8, 5), line(-0.8, 5.1)
        too_slow = line(1.5, 9)
        chosen = pick_distinct([too_slow, south, twin, north, fastest])
        self.assertEqual(chosen, [fastest, north, south])

    def test_rejects_out_and_back_spurs(self):
        there = [(40, -100 + i * 0.02) for i in range(100)]
        spur = [(40 + i * 0.02, -98) for i in range(30)]
        after = [(40, -98 + i * 0.02) for i in range(100)]
        route = make_route([*there, *spur, *spur[::-1], *after], 4)
        self.assertGreater(route.backtrack_miles(), 20)
        self.assertEqual(pick_distinct([line(0, 4), route]), [pick_distinct([line(0, 4)])[0]])
