"""The whole request path, with only the HTTP layer replaced."""

import re
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase

from planner.clients import routing, weather
from planner.clients.http import UpstreamError
from planner.domain.risk import Weather

ORIGIN, DESTINATION = [32.78, -96.8], [29.76, -95.37]


def encode(points, precision=6):
    out, previous = "", (0, 0)
    for point in points:
        scaled = tuple(round(v * 10**precision) for v in point)
        for now, before in zip(scaled, previous):
            value = (now - before) << 1
            value = ~value if value < 0 else value
            while value >= 0x20:
                out += chr((0x20 | (value & 0x1F)) + 63)
                value >>= 5
            out += chr(value + 63)
        previous = scaled
    return out


def trip(bulge, hours):
    points = [
        (
            32.78 - 3.02 * i / 100,
            -96.8 + 1.43 * i / 100 + bulge * (1 - (i / 50 - 1) ** 2),
        )
        for i in range(101)
    ]
    maneuver = {"time": hours * 3600, "length": 240, "end_shape_index": 100}
    return {
        "legs": [
            {
                "shape": encode(points),
                "summary": {"length": 240},
                "maneuvers": [maneuver | {"street_names": ["I 45 South"]}],
            }
        ]
    }


def fake_upstream(wind_for):
    """Valhalla with three routes, and weather decided by longitude."""

    def fetch(service, method, url, **kwargs):
        if "/route" in url:
            return {
                "trip": trip(0, 4),
                "alternates": [{"trip": trip(0.9, 4.5)}, {"trip": trip(-0.9, 5)}],
            }
        params = kwargs["params"]
        if params["timezone"] == "auto":
            return {"timezone": "America/Chicago"}
        start, end = (
            datetime.fromisoformat(params[k]) for k in ("start_hour", "end_hour")
        )
        count = int((end - start) / timedelta(hours=1)) + 1
        zeros = [0.0] * count
        return [
            {
                "hourly": {
                    "wind_speed_10m": [wind_for(float(lon))] * count,
                    "wind_gusts_10m": zeros,
                    "rain": zeros,
                    "showers": zeros,
                    "snowfall": zeros,
                }
            }
            for lon in str(params["longitude"]).split(",")
        ]

    return fetch


class ApiTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def plan(self, wind_for=lambda lon: 5.0, **changes):
        tomorrow = datetime.now(UTC) + timedelta(days=1)
        body = {
            "origin": ORIGIN,
            "destination": DESTINATION,
            "departure": f"{tomorrow:%Y-%m-%d}T06:00",
            "load_lb": 35000,
            "interval_miles": 25,
        } | changes
        fetch = fake_upstream(wind_for)
        with (
            patch("planner.clients.routing.fetch_json", fetch),
            patch("planner.clients.weather.fetch_json", fetch),
        ):
            return self.client.post("/api/plan", body, content_type="application/json")

    def test_calm_weather_recommends_the_fastest_of_three(self):
        data = self.plan().json()
        self.assertEqual(len(data["routes"]), 3)
        self.assertEqual(data["recommended_id"], 0)
        self.assertIn("fastest route", data["reason"])
        # 06:00 in Texas, not 06:00 UTC.
        self.assertTrue(re.search(r"T1[12]:00:00Z$", data["departure"]))

    def test_a_slower_route_wins_when_the_fast_one_is_windy(self):
        # The eastern bulge (route 1) stays clear of the wind further west.
        data = self.plan(lambda lon: 40.0 if -96.3 < lon < -95.8 or lon < -96.9 else 5.0).json()
        fast, east, _ = data["routes"]
        self.assertLess(east["miles_by_level"][2], fast["miles_by_level"][2])
        self.assertEqual(data["recommended_id"], 1)

    def test_heavy_load_in_severe_wind_blocks_every_route(self):
        self.assertIsNotNone(self.plan(lambda lon: 50.0, load_lb=30000).json()["recommended_id"])
        data = self.plan(lambda lon: 50.0, load_lb=30001).json()
        self.assertIsNone(data["recommended_id"])
        self.assertTrue(all(route["blocked"] for route in data["routes"]))

    def test_rejects_bad_input(self):
        for changes in (
            {"interval_miles": 30},
            {"load_lb": -1},
            {"departure": "2020-01-01T06:00"},
            {"departure": "2026-02-31T06:00"},
            {"destination": ORIGIN},
            {"origin": [95, 0]},
        ):
            with self.subTest(changes):
                response = self.plan(**changes)
                self.assertEqual(response.status_code, 400)
                self.assertIn("detail", response.json())

    def test_heatmap_covers_49_hours(self):
        body = {
            "corridor": [ORIGIN, DESTINATION],
            "start": f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}",
            "load_lb": 45000,
        }
        with patch("planner.clients.weather.fetch_json", fake_upstream(lambda lon: 40.0)):
            data = self.client.post("/api/heatmap", body, content_type="application/json").json()
        self.assertEqual(len(data["layers"]["risk"]), 49)
        self.assertEqual(len(data["layers"]["risk"][0]), len(data["nodes"]))
        self.assertEqual(data["layers"]["risk"][0][0], 3.5)  # the load rule applies here too


class RoutingResilienceTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def find(self, fetch):
        with patch("planner.clients.routing.fetch_json", fetch):
            return routing.find_routes(tuple(ORIGIN), tuple(DESTINATION), 35000)

    def test_failed_detours_only_cost_their_own_option(self):
        def fetch(service, method, url, **kwargs):
            if len(kwargs["json"]["locations"]) == 3:
                raise UpstreamError("down")
            return {"trip": trip(0, 4)}

        options = self.find(fetch)
        self.assertEqual((len(options.routes), options.for_trucks), (1, True))

    def test_car_routes_are_marked_when_truck_routing_is_down(self):
        def fetch(service, method, url, **kwargs):
            if "/driving/" not in url:
                raise UpstreamError("down")
            step = {"distance": 386_243, "duration": 14_400, "ref": "I 45"}
            shape = trip(0, 4)["legs"][0]["shape"]
            route = {"geometry": shape, "distance": 386_243, "legs": [{"steps": [step]}]}
            return {"routes": [route]}

        options = self.find(fetch)
        self.assertFalse(options.for_trucks)
        self.assertEqual(options.routes[0].name, "I-45")
        self.assertAlmostEqual(options.routes[0].duration, 14_400)


class ForecastTests(SimpleTestCase):
    def test_wind_is_interpolated_and_rain_uses_the_hour_ending(self):
        start = datetime(2026, 1, 5, 6, tzinfo=UTC)
        forecast = weather.HourlyForecast(start, [10, 20], [20, 30], [0.0, 0.4], [0.0, 1.0])
        self.assertEqual(
            forecast.at(start + timedelta(minutes=30)),
            Weather(wind_mph=15, gust_mph=25, rain_in_hr=0.4, snow_in_hr=1.0),
        )
        self.assertEqual(forecast.at(start).rain_in_hr, 0.0)
