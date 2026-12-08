import unittest
from datetime import date, time as dtime

import pandas as pd

import market_hours as mh

FULL = (dtime(9, 30), dtime(16, 0))
# Week of Dec 7, 2026 (Mon-Fri) plus a half day on Thu Dec 24 and Christmas closed
DAYS = {date(2026, 12, d): FULL for d in (7, 8, 9, 10, 11, 14)}
DAYS[date(2026, 12, 24)] = (dtime(9, 30), dtime(13, 0), dtime(17, 0))


def at(s):
    return pd.Timestamp(s, tz="America/New_York")


class SessionTests(unittest.TestCase):
    def test_weekday_sessions(self):
        self.assertEqual(mh.session(at("2026-12-08 03:59"), DAYS), "overnight")
        self.assertEqual(mh.session(at("2026-12-08 04:00"), DAYS), "pre")
        self.assertEqual(mh.session(at("2026-12-08 09:30"), DAYS), "regular")
        self.assertEqual(mh.session(at("2026-12-08 16:00"), DAYS), "after")
        self.assertEqual(mh.session(at("2026-12-08 20:00"), DAYS), "overnight")

    def test_weekend_opens_sunday_evening_and_closes_friday_evening(self):
        self.assertEqual(mh.session(at("2026-12-11 20:30"), DAYS), "closed")   # Friday night
        self.assertEqual(mh.session(at("2026-12-12 12:00"), DAYS), "closed")   # Saturday
        self.assertEqual(mh.session(at("2026-12-13 19:59"), DAYS), "closed")   # Sunday before 8 PM
        self.assertEqual(mh.session(at("2026-12-13 20:00"), DAYS), "overnight")  # Sunday night -> Monday

    def test_half_day_and_holiday(self):
        self.assertEqual(mh.session(at("2026-12-24 13:30"), DAYS), "after")
        self.assertEqual(mh.session(at("2026-12-24 17:30"), DAYS), "closed")   # half day: after-hours ends 17:00
        self.assertEqual(mh.session(at("2026-12-24 20:30"), DAYS), "closed")   # Christmas isn't a trading day

    def test_parse_calendar(self):
        rows = [{"date": "2026-12-24", "open": "09:30", "close": "13:00", "session_close": "1700"}]
        self.assertEqual(mh.parse_calendar(rows), {date(2026, 12, 24): (dtime(9, 30), dtime(13, 0), dtime(17, 0))})


if __name__ == "__main__":
    unittest.main()
