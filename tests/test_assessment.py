import unittest

import numpy as np
import pandas as pd

import assessment
import config


def make_bars(n=120, drift=0.002, seed=1):
    rng = np.random.default_rng(seed)
    close = 100 * np.cumprod(1 + drift + rng.normal(0, 0.01, n))
    idx = pd.date_range("2026-01-01", periods=n, freq="B", tz="UTC")
    return pd.DataFrame({"open": close * 0.998, "high": close * 1.01, "low": close * 0.99,
                         "close": close, "volume": rng.integers(900_000, 1_100_000, n).astype(float)}, index=idx)


class AssessmentTests(unittest.TestCase):
    def test_too_little_history(self):
        self.assertFalse(assessment.assess(make_bars(30))["ok"])

    def test_levels_follow_bracket_rules(self):
        a = assessment.assess(make_bars())
        self.assertTrue(a["ok"])
        self.assertLessEqual(a["zone_low"], a["zone_high"])
        self.assertAlmostEqual(a["entry_ref"] - a["stop"], config.STOP_LOSS_ATR_MULTIPLIER * a["atr"], places=6)
        self.assertAlmostEqual(a["target"] - a["entry_ref"], config.TAKE_PROFIT_ATR_MULTIPLIER * a["atr"], places=6)
        self.assertLess(a["risk_usd"], 0)
        self.assertGreater(a["reward_usd"], 0)

    def test_trend_direction(self):
        self.assertEqual(assessment.assess(make_bars(drift=0.006))["trend"], "Uptrend")
        self.assertEqual(assessment.assess(make_bars(drift=-0.006))["trend"], "Downtrend")

    def test_stress_blocks_buy_status(self):
        bars = make_bars()
        a = assessment.assess(bars, market_stressed=True)
        if a["entry_ok"]:
            self.assertIn("paused", a["status"])
        self.assertNotEqual(a["status"], "The bot would buy at the next cycle")


class ForwardOddsTests(unittest.TestCase):
    def test_needs_history(self):
        self.assertFalse(assessment.forward_odds(make_bars(120))["ok"])

    def test_rising_stock_is_bullish(self):
        o = assessment.forward_odds(make_bars(800, drift=0.003))
        self.assertTrue(o["ok"])
        self.assertEqual([h["label"] for h in o["horizons"]], ["1 week", "2 weeks", "1 month"])
        for h in o["horizons"]:
            self.assertTrue(h["bullish"])
            self.assertGreater(h["usd_per_share"], 0)
            self.assertAlmostEqual(h["p_up"] + h["p_down"], 1.0)
            self.assertLess(h["price_lo"], h["price_hi"])

    def test_falling_stock_is_bearish(self):
        for h in assessment.forward_odds(make_bars(800, drift=-0.003))["horizons"]:
            self.assertFalse(h["bullish"])
            self.assertLess(h["usd_position"], 0)


if __name__ == "__main__":
    unittest.main()
