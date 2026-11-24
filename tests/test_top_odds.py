import unittest

import numpy as np
import pandas as pd

from research import top_odds


def synthetic(n_days=600, n_stocks=150, seed=3):
    rng = np.random.default_rng(seed)
    drift = rng.normal(0.0003, 0.0006, n_stocks)
    vol = rng.uniform(0.012, 0.03, n_stocks)
    rets = rng.normal(drift, vol, size=(n_days, n_stocks))
    idx = pd.bdate_range("2022-01-03", periods=n_days).date
    return pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=idx,
                        columns=[f"S{i:03d}" for i in range(n_stocks)])


class CleanPricesTests(unittest.TestCase):
    def test_bad_print_cuts_history_before_it(self):
        px = synthetic(300, 3)
        px.iloc[150:, 0] *= 40  # bankruptcy-relisting style jump
        clean = top_odds.clean_prices(px)
        self.assertTrue(clean.iloc[:151, 0].isna().all())
        self.assertFalse(clean.iloc[151:, 0].isna().any())
        self.assertFalse(clean.iloc[:, 1].isna().any())

    def test_flat_placeholder_prices_are_blanked(self):
        px = synthetic(300, 2)
        px.iloc[:100, 0] = 10.0
        clean = top_odds.clean_prices(px)
        self.assertTrue(clean.iloc[20:100, 0].isna().all())


class ScoringTests(unittest.TestCase):
    def test_pinned_low_vol_stock_is_ineligible(self):
        px = synthetic()
        px["PIN"] = 50 * np.exp(np.linspace(0, 0.05, len(px)))  # smooth, ~0 volatility: buyout-pinned
        px["PIN"] += np.random.default_rng(1).normal(0, 0.001, len(px))
        f = top_odds.features(px)
        for m in top_odds.METHODS:
            self.assertTrue(np.isnan(top_odds.scores(f, m).iloc[-1]["PIN"]), m)

    def test_backtest_shapes_and_bounds(self):
        px = synthetic()
        f = top_odds.features(px)
        bt = top_odds.backtest(px, f, "M1")
        self.assertEqual(set(bt["horizon"]), set(top_odds.HORIZONS))
        self.assertTrue(bt["hit"].between(0, 1).all())
        s = top_odds.summarize(bt)
        self.assertIn("1 month", s)
        lo, hi = s["1 month"]["hit_lift_ci"]
        self.assertLessEqual(lo, hi)

    def test_block_ci_contains_mean(self):
        x = pd.Series(np.random.default_rng(0).normal(0.02, 0.05, 200))
        mean, lo, hi = top_odds.block_ci(x, 4)
        self.assertLess(lo, mean)
        self.assertGreater(hi, mean)

    def test_phi(self):
        self.assertAlmostEqual(float(top_odds.phi(0.0)), 0.5)
        self.assertGreater(float(top_odds.phi(1.0)), 0.84)


if __name__ == "__main__":
    unittest.main()
