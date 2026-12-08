import unittest

import numpy as np
import pandas as pd

import whatif


def bars(closes, highs=None, lows=None, opens=None):
    closes = np.asarray(closes, float)
    return pd.DataFrame({"open": opens if opens is not None else closes,
                         "high": highs if highs is not None else closes,
                         "low": lows if lows is not None else closes, "close": closes,
                         "volume": 1000}, index=pd.date_range("2025-01-01", periods=len(closes), freq="B"))


class WhatIfMathTests(unittest.TestCase):
    def test_pnl_and_average_in(self):
        self.assertEqual(whatif.pnl(1500, 0.56, 0.62), (1500 * (0.62 - 0.56), 0.62 / 0.56 - 1))
        total, avg = whatif.average_in(1500, 0.56, 500, 0.48)
        self.assertEqual(total, 2000)
        self.assertAlmostEqual(avg, 0.54)

    def test_touch_odds_on_a_steady_rise(self):
        b = bars([100 * 1.01 ** i for i in range(40)])          # +1% every day
        self.assertEqual(whatif.touch_odds(b, 1.04, 5), 1.0)   # +5% in 5 days always reaches +4%
        self.assertEqual(whatif.touch_odds(b, 1.06, 5), 0.0)
        self.assertEqual(whatif.touch_odds(b, 0.98, 5), 0.0)   # never dips

    def test_race_same_day_counts_as_stop_and_gaps_fill_at_open(self):
        # day 1 touches both +5% and -5%: cautious reading = stop first
        b = bars([100, 100, 100], highs=[100, 106, 100], lows=[100, 94, 100])
        r = whatif.race(b, 1.05, 0.95, 1)
        self.assertEqual((r["target"], r["stop"]), (0.0, 0.5))
        # gap down through the stop sells at the open, below the stop
        b = bars([100, 90], opens=[100, 90], highs=[100, 91], lows=[100, 89])
        r = whatif.race(b, 1.05, 0.95, 1)
        self.assertEqual(r["stop"], 1.0)
        self.assertAlmostEqual(r["exit_stop"], 0.90)

    def test_race_neither_exits_at_last_close(self):
        b = bars([100, 101, 102])
        r = whatif.race(b, 1.10, 0.90, 2)
        self.assertEqual(r["neither"], 1.0)
        self.assertAlmostEqual(r["avg_exit"], 1.02)

    def test_ladder_rows(self):
        b = bars([100 * 1.01 ** i for i in range(40)])
        df = whatif.ladder(b, 100, 10, 90, 5, {"Now": 100, "Target": 104, "Stop": 95})
        self.assertEqual(list(df["Scenario"]), ["Target", "Now", "Stop"])
        self.assertTrue(np.isnan(df.loc[1, "Reached %"]) or df.loc[1, "Reached %"] is None)
        self.assertAlmostEqual(df.loc[0, "P&L $"], 140)
        self.assertEqual(df.loc[0, "Reached %"], 100.0)


if __name__ == "__main__":
    unittest.main()
