import unittest
from datetime import time as dtime
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd

import lookup_engine

ET = "America/New_York"


def _bars_frame(symbol, index, **cols):
    idx = pd.MultiIndex.from_arrays([[symbol] * len(index), index], names=["symbol", "timestamp"])
    return pd.DataFrame(cols, index=idx)


def _daily(symbol, end_day="2026-11-24", n=120, close=50.0, vol=1_000_000):
    days = pd.bdate_range(end=end_day, periods=n)
    idx = pd.DatetimeIndex([pd.Timestamp(d, tz=ET).tz_convert("UTC") for d in days])
    c = np.linspace(close * 0.8, close, n)
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": float(vol)}, index=idx)


def _intraday(day: str, start: str, end: str, freq: str, vol: float, price: float = 50.0):
    idx = pd.date_range(f"{day} {start}", f"{day} {end}", freq=freq, tz=ET, inclusive="left").tz_convert("UTC")
    return pd.DataFrame({"open": price, "high": price + 1, "low": price - 1, "close": price, "volume": vol}, index=idx)


class PaceTests(unittest.TestCase):
    def test_twice_the_usual_morning_volume_is_pace_two(self):
        past = pd.concat([_intraday(d, "09:30", "16:00", "5min", 100.0)
                          for d in ("2026-11-18", "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24")])
        today = _intraday("2026-11-25", "09:30", "09:47", "1min", 40.0)  # 40/min vs 20/min usual (100 per 5 min)
        self.assertAlmostEqual(lookup_engine.pace_ratio(today, past, dtime(9, 45)), 2.0)

    def test_no_pace_in_the_first_minutes_or_without_history(self):
        today = _intraday("2026-11-25", "09:30", "09:33", "1min", 40.0)
        past = _intraday("2026-11-24", "09:30", "16:00", "5min", 100.0)
        self.assertIsNone(lookup_engine.pace_ratio(today, past, dtime(9, 30)))
        self.assertIsNone(lookup_engine.pace_ratio(today, past, dtime(9, 45)))  # only 1 past session, need 3


class LiveTodayTests(unittest.TestCase):
    def test_todays_bar_comes_from_iex_with_paced_volume(self):
        now = pd.Timestamp("2026-11-25 09:47", tz=ET).tz_convert("UTC").to_pydatetime()
        hist = {"XYZ": _daily("XYZ")}
        past = pd.concat([_intraday(d, "09:30", "16:00", "5min", 100.0)
                          for d in ("2026-11-18", "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24")])
        today = _intraday("2026-11-25", "09:30", "09:47", "1min", 40.0, price=55.0)

        def get_stock_bars(req):
            frame = today if req.timeframe.amount == 1 else past
            return SimpleNamespace(df=_bars_frame("XYZ", frame.index, **{c: frame[c].values for c in frame}))

        out, meta = lookup_engine.live_today(SimpleNamespace(get_stock_bars=get_stock_bars), ["XYZ"], hist, now)
        bars = out["XYZ"]
        self.assertEqual(len(bars), 121)  # 120 completed sessions + today's live bar
        last = bars.iloc[-1]
        self.assertEqual(bars.index[-1].tz_convert(ET).date().isoformat(), "2026-11-25")
        self.assertEqual(last["close"], 55.0)
        self.assertAlmostEqual(last["volume"], 2_000_000)  # pace 2.0 x normal 1M a day
        self.assertAlmostEqual(meta["XYZ"]["pace"], 2.0)

    def test_symbol_without_iex_trades_keeps_sip_bars(self):
        now = pd.Timestamp("2026-11-25 09:47", tz=ET).tz_convert("UTC").to_pydatetime()
        hist = {"XYZ": _daily("XYZ")}
        empty = SimpleNamespace(df=pd.DataFrame())
        out, meta = lookup_engine.live_today(SimpleNamespace(get_stock_bars=lambda req: empty), ["XYZ"], hist, now)
        self.assertIs(out["XYZ"], hist["XYZ"])
        self.assertEqual(meta, {})


class SnapshotWindowTests(unittest.TestCase):
    def _run_at(self, hhmm: str, is_open=True):
        import main
        main.LOOKUP_SNAPSHOT_JOB.update(done=None, thread=None)
        fake_now = pd.Timestamp(f"2026-11-25 {hhmm}", tz=ET)
        with mock.patch.object(main.pd.Timestamp, "now", return_value=fake_now), \
                mock.patch("threading.Thread") as thread:
            main.maybe_snapshot_lookups(SimpleNamespace(is_open=is_open, next_open=None))
            return thread.called

    def test_runs_only_between_945_and_10(self):
        self.assertFalse(self._run_at("09:40"))
        self.assertTrue(self._run_at("09:45"))
        self.assertTrue(self._run_at("09:59"))
        self.assertFalse(self._run_at("10:00"))
        self.assertFalse(self._run_at("09:50", is_open=False))

    def test_runs_once_per_day(self):
        import main
        self.assertTrue(self._run_at("09:46"))
        fake_now = pd.Timestamp("2026-11-25 09:52", tz=ET)
        with mock.patch.object(main.pd.Timestamp, "now", return_value=fake_now), \
                mock.patch("threading.Thread") as thread:
            main.maybe_snapshot_lookups(SimpleNamespace(is_open=True, next_open=None))
            self.assertFalse(thread.called)


if __name__ == "__main__":
    unittest.main()
