import unittest

import numpy as np
import pandas as pd

import crypto


def bars(closes, volumes=None, wick=0.001):
    closes = np.asarray(closes, dtype=float)
    volumes = np.full(len(closes), 10.0) if volumes is None else np.asarray(volumes, dtype=float)
    return pd.DataFrame({"close": closes, "high": closes * (1 + wick), "volume": volumes})


class CryptoRuleTests(unittest.TestCase):
    def breakout_series(self):
        # 24h of 5-min bars: drift up, consolidate, then break the 4h high on heavy volume.
        base = list(np.linspace(100, 104, 240)) + [104.0] * 42
        closes = base + [104.5, 105.0, 105.6, 106.0, 106.5, 107.0]
        volumes = [10.0] * (len(closes) - 6) + [40.0] * 6
        return bars(closes, volumes)

    def test_signals_detect_breakout(self):
        sig = crypto.compute_signals(self.breakout_series())
        self.assertGreater(sig["price"], sig["breakout_level"])
        self.assertTrue(sig["ema_rising"])
        self.assertGreater(sig["volume_ratio"], 1.5)
        sig["dollar_volume"] = 1_000_000
        self.assertTrue(crypto.is_breakout(sig, spread=0.001))

    def test_rejects_wide_spread_thin_volume_and_no_surge(self):
        sig = crypto.compute_signals(self.breakout_series())
        sig["dollar_volume"] = 1_000_000
        self.assertFalse(crypto.is_breakout(sig, spread=0.01))
        self.assertFalse(crypto.is_breakout({**sig, "dollar_volume": 1_000}, spread=0.001))
        self.assertFalse(crypto.is_breakout({**sig, "volume_ratio": 1.0}, spread=0.001))

    def test_rejects_downtrend(self):
        sig = crypto.compute_signals(bars(np.linspace(110, 100, 288)))
        sig["dollar_volume"] = 1_000_000
        self.assertFalse(crypto.is_breakout(sig, spread=0.001))

    def test_trailing_stop_only_moves_up(self):
        entry, stop0 = 100.0, 97.5
        self.assertEqual(crypto.trailing_stop(entry, 101.0, stop0), stop0)          # not yet +2%
        be = crypto.trailing_stop(entry, 102.0, stop0)
        self.assertAlmostEqual(be, 100.5)                                           # breakeven + fees
        trail = crypto.trailing_stop(entry, 110.0, be)
        self.assertAlmostEqual(trail, 110.0 * (1 - 0.015))                          # trails the peak
        self.assertEqual(crypto.trailing_stop(entry, 105.0, trail), trail)          # never lowers

    def test_symbol_and_rounding_helpers(self):
        self.assertEqual(crypto.position_symbol("BTC/USD"), "BTCUSD")
        self.assertEqual(crypto.round_qty(0.123456789), 0.12345678)
        self.assertEqual(crypto.round_px(57742.1234), 57742.12)
        self.assertEqual(crypto.round_px(1.234567), 1.2346)


if __name__ == "__main__":
    unittest.main()
