from django.test import SimpleTestCase

from planner.domain.risk import (
    Level,
    Weather,
    assess,
    rain_level,
    severities,
    snow_level,
    wind_level,
)

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = Level


class ThresholdTests(SimpleTestCase):
    def check(self, function, cases):
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(function(value), expected)

    def test_wind(self):
        self.check(
            lambda mph: wind_level(mph, 0),
            [(0, LOW), (24.9, LOW), (25, MODERATE), (34.9, MODERATE), (35, HIGH), (44.9, HIGH),
             (45, SEVERE), (54.9, SEVERE), (55, NO_TRAVEL)],
        )

    def test_rain(self):
        self.check(
            rain_level,
            [(0, LOW), (0.09, LOW), (0.10, MODERATE), (0.25, HIGH), (0.50, SEVERE),
             (1.00, SEVERE), (1.01, NO_TRAVEL)],
        )

    def test_snow(self):
        self.check(
            snow_level,
            [(0, LOW), (0.49, LOW), (0.5, MODERATE), (1.0, HIGH), (2.0, SEVERE), (3.0, SEVERE),
             (3.1, NO_TRAVEL)],
        )


class LoadRuleTests(SimpleTestCase):
    def test_load_rules_apply_strictly_above_the_limit(self):
        for mph, load, expected in [
            (55, 0, NO_TRAVEL),
            (50, 30_000, SEVERE),
            (50, 30_001, NO_TRAVEL),
            (40, 40_000, HIGH),
            (40, 40_001, SEVERE),
            (30, 80_000, MODERATE),
        ]:
            with self.subTest(mph=mph, load=load):
                self.assertEqual(wind_level(mph, load), expected)


class AssessTests(SimpleTestCase):
    def test_worst_condition_wins(self):
        result = assess(Weather(wind_mph=30, gust_mph=40, rain_in_hr=0.3, snow_in_hr=0), 0)
        self.assertEqual((result.level, result.cause), (HIGH, "rain"))

    def test_reports_load_adjustment(self):
        windy = Weather(wind_mph=40, gust_mph=50, rain_in_hr=0, snow_in_hr=0)
        self.assertFalse(assess(windy, 40_000).load_adjusted)
        self.assertTrue(assess(windy, 45_000).load_adjusted)

    def test_heatmap_severity_agrees_with_the_level(self):
        for wind in range(0, 70):
            for rain in (0, 0.1, 0.25, 0.7, 1.0, 1.5):
                for load in (0, 35_000, 45_000):
                    weather = Weather(wind, wind, rain, 0)
                    severity = severities(weather, load)["risk"]
                    self.assertEqual(int(severity), assess(weather, load).level)
