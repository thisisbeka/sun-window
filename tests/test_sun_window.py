import csv
import math
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from sun_window import calculate, render, solar_terms, write_csv


class SunTests(unittest.TestCase):
    def test_equinox_at_equator(self):
        report = calculate(date(2026, 3, 20), 0, 0, ZoneInfo("UTC"))
        self.assertAlmostEqual(report.daylight / 60, 726.7, delta=1)
        self.assertEqual(report.rises[0].hour, 6)
        self.assertEqual(report.sets[0].hour, 18)

    def test_solstice_declination(self):
        dec, correction = solar_terms(1718971200)
        self.assertAlmostEqual(math.degrees(dec), 23.44, delta=.05)
        self.assertAlmostEqual(correction, -2, delta=.5)

    def test_cross_midnight_sun(self):
        report = calculate(date(2026, 5, 17), 69.6492, 18.9553, ZoneInfo("Europe/Oslo"))
        self.assertLess(report.sets[0], report.rises[0])
        self.assertAlmostEqual(report.daylight / 60, 1366, delta=2)

    def test_polar_conditions_both_hemispheres(self):
        for lat, state in [(90, "light"), (-90, "dark")]:
            report = calculate(date(2026, 6, 21), lat, 15, ZoneInfo("UTC"))
            self.assertEqual(report.rises + report.sets, [])
            self.assertEqual(report.daylight, 86400 if state == "light" else 0)
            self.assertEqual(report.state, state)

    def test_dst_both_directions(self):
        ny = ZoneInfo("America/New_York")
        for day, hours in [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)]:
            report = calculate(day, 40.7128, -74.006, ny)
            self.assertEqual(report.duration, hours * 3600)
            actual = report.sets[0].timestamp() - report.rises[0].timestamp()
            self.assertAlmostEqual(actual, report.daylight, places=4)

    def test_same_nearby_location_different_zone(self):
        day = date(2026, 4, 3)
        a = calculate(day, 51.48, 0, ZoneInfo("UTC"))
        b = calculate(day, 51.48, 0, ZoneInfo("Europe/London"))
        self.assertAlmostEqual(a.rises[0].timestamp(), b.rises[0].timestamp(), delta=1)
        self.assertEqual(a.rises[0].hour + 1, b.rises[0].hour)

    def test_skipped_date(self):
        report = calculate(date(2011, 12, 30), -13.8, -171.8, ZoneInfo("Pacific/Apia"))
        self.assertEqual(report.state, "skipped")

    def test_invalid_input(self):
        for lat, lon in [(90.01, 0), (0, 181), (0, float("nan"))]:
            with self.assertRaises(ValueError):
                calculate(date(2026, 3, 2), lat, lon, ZoneInfo("UTC"))
        run = subprocess.run([sys.executable, "sun_window.py", "2026-06-01", "--lat", "10",
                              "--lon", "10", "--zone", "Planet/Missing"], capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertNotIn(b"Traceback", run.stderr)

    def test_outputs(self):
        zone = ZoneInfo("Asia/Almaty")
        report = calculate(date(2026, 6, 21), 43.2389, 76.8897, zone)
        ElementTree.fromstring(render([report], 43.2389, 76.8897, zone))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "report.csv")
            write_csv([report], path)
            with path.open(encoding="utf-8") as stream:
                row = next(csv.DictReader(stream))
            self.assertLess(abs(int(row["daylight_s"]) / 60 - 924), 1)
            self.assertEqual(row["state"], "regular")

    def test_example(self):
        ElementTree.parse("examples/tromso.svg")
        with open("examples/tromso.csv", encoding="utf-8") as source:
            rows = list(csv.DictReader(source))
        self.assertEqual(len(rows), 365)
        self.assertEqual(rows[0]["state"], "dark")
        self.assertEqual(rows[171]["state"], "light")
