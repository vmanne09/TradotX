import unittest

import numpy as np
import pandas as pd

import indicators


class StressPauseTests(unittest.TestCase):
    def test_calm_uptrend_is_not_stressed(self):
        closes = pd.Series(np.linspace(500, 560, 80) * (1 + 0.002 * np.sin(np.arange(80))))
        stressed, dd, vol = indicators.market_stress(closes)
        self.assertFalse(stressed)
        self.assertGreater(dd, -0.05)

    def test_drawdown_triggers_pause(self):
        closes = pd.Series(list(np.linspace(500, 560, 70)) + list(np.linspace(560, 520, 10)))
        stressed, dd, _ = indicators.market_stress(closes)
        self.assertTrue(stressed)
        self.assertLessEqual(dd, -0.05)

    def test_high_volatility_triggers_pause(self):
        rng = np.random.default_rng(3)
        closes = pd.Series(550 * np.cumprod(1 + rng.normal(0.002, 0.025, 80)))
        _, _, vol = indicators.market_stress(closes)
        self.assertGreater(vol, 0.20)
        self.assertTrue(indicators.market_stress(closes)[0])

    def test_short_history_never_blocks(self):
        self.assertEqual(indicators.market_stress(pd.Series([500.0] * 30)), (False, 0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
