import unittest

import pandas as pd

import indicators


class IndicatorsRegimeTests(unittest.TestCase):
    def test_detect_market_regime_bull(self):
        closes = [100 + i for i in range(80)]
        df = pd.DataFrame({
            "close": closes,
            "high": [c + 1 for c in closes],
            "low": [c - 1 for c in closes],
            "volume": [100000] * len(closes),
        })
        out = indicators.calculate_technical_indicators(df)
        self.assertEqual(indicators.detect_market_regime(out), "bull")

    def test_detect_market_regime_bear(self):
        closes = [200 - i for i in range(80)]
        df = pd.DataFrame({
            "close": closes,
            "high": [c + 1 for c in closes],
            "low": [c - 1 for c in closes],
            "volume": [100000] * len(closes),
        })
        out = indicators.calculate_technical_indicators(df)
        self.assertEqual(indicators.detect_market_regime(out), "bear")


if __name__ == "__main__":
    unittest.main()
