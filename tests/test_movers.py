import unittest
from types import SimpleNamespace

import numpy as np
import pandas as pd

import movers


def _bars(closes, volumes):
    idx = pd.bdate_range(end="2026-11-30", periods=len(closes))
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame({"open": c * 0.99, "high": c * 1.02, "low": c * 0.97, "close": c,
                         "volume": np.asarray(volumes, dtype=float)}, index=idx)


def _uptrend_pop(n=120, last_jump=0.06):
    """Steady climb, a small pullback, then a high-volume up day."""
    closes = list(np.linspace(3.0, 6.0, n - 4)) + [5.9, 5.8, 5.75]
    closes.append(closes[-1] * (1 + last_jump))
    vols = [2e6] * (n - 1) + [8e6]
    return _bars(closes, vols)


def _falling_bounce(n=120):
    closes = list(np.linspace(9.0, 3.0, n - 1)) + [3.6]
    return _bars(closes, [2e6] * (n - 1) + [9e6])


class MoverTests(unittest.TestCase):
    def test_candidates_merge_and_drop_odd_classes(self):
        g = [SimpleNamespace(symbol="AAA", price=4.0), SimpleNamespace(symbol="BRK.B", price=5.0)]
        a = [{"symbol": "BBB"}, {"symbol": "AAA"}, {"symbol": "ABCDEF"}]
        self.assertEqual(movers.candidates(g, a), {"AAA": 4.0, "BBB": None})

    def test_uptrend_pop_qualifies_with_all_required(self):
        r = movers.assess("UPP", _uptrend_pop())
        self.assertIsNotNone(r)
        self.assertEqual([n for n, _, _ in r["checks"]], list(movers.CHECKS))
        ok = {n for n, p, _ in r["checks"] if p}
        self.assertIn("Uptrend", ok, r["checks"])
        self.assertGreaterEqual(len(ok), 3)
        self.assertTrue(r["qualifies"])

    def test_bounce_in_downtrend_fails_uptrend(self):
        r = movers.assess("DWN", _falling_bounce())
        self.assertIsNotNone(r)
        self.assertFalse(r["qualifies"])
        self.assertIn(("Uptrend", False), [(n, p) for n, p, _ in r["checks"]])

    def test_filters_price_volume_change_and_history(self):
        pricey = _uptrend_pop()
        pricey[["open", "high", "low", "close"]] *= 3  # ~$18
        self.assertIsNone(movers.assess("BIG", pricey))
        thin = _uptrend_pop()
        thin["volume"] = 1e5
        self.assertIsNone(movers.assess("THN", thin))
        self.assertIsNone(movers.assess("DN", _uptrend_pop(last_jump=-0.05)))
        self.assertIsNone(movers.assess("NEW", _uptrend_pop().iloc[-30:]))

    def test_qualifies_needs_uptrend_plus_three_ticks(self):
        def chk(band, vol, up, trend):
            return [("RSI in buy band", band, ""), ("Volume participation", vol, ""),
                    ("RSI turning up", up, ""), ("Uptrend", trend, "")]
        self.assertTrue(movers.qualifies(chk(True, True, True, True)))    # 4 of 4
        self.assertTrue(movers.qualifies(chk(False, True, True, True)))   # 3 incl. uptrend
        self.assertTrue(movers.qualifies(chk(True, False, True, True)))
        self.assertTrue(movers.qualifies(chk(True, True, False, True)))
        self.assertFalse(movers.qualifies(chk(True, True, True, False)))  # 3 but no uptrend
        self.assertFalse(movers.qualifies(chk(False, False, True, True)))  # only 2

    def test_rank_order(self):
        rows = [{"symbol": "A", "qualifies": False, "passed": 3, "volume": 9e9},
                {"symbol": "B", "qualifies": True, "passed": 3, "volume": 5e6},
                {"symbol": "C", "qualifies": True, "passed": 4, "volume": 1e6},
                {"symbol": "D", "qualifies": True, "passed": 3, "volume": 7e6}, None]
        self.assertEqual([r["symbol"] for r in movers.rank(rows)], ["C", "D", "B", "A"])

    def test_select_with_chosen_checks(self):
        def row(sym, band, vol, up, trend, volume=1e6):
            chk = [("RSI in buy band", band, ""), ("Volume participation", vol, ""),
                   ("RSI turning up", up, ""), ("Uptrend", trend, "")]
            return {"symbol": sym, "checks": chk, "passed": sum([band, vol, up, trend]), "volume": volume}
        rows = [row("A", True, True, True, False, 9e6), row("B", False, True, True, True, 2e6),
                row("C", True, True, True, True), row("D", False, False, True, False, 5e6), None]
        sel = lambda req, n: [r["symbol"] for r in movers.select(rows, req, n)]
        self.assertEqual(sel(["Uptrend"], 3), ["C", "B"])                    # default rule
        self.assertEqual(sel(["Volume participation", "RSI turning up"], 0), ["C", "A", "B"])
        self.assertEqual(sel([], 4), ["C"])
        self.assertEqual(sel([], 0), ["C", "A", "B", "D"])                  # no filter: everything
        self.assertEqual(sel(["RSI in buy band"], 2), ["C", "A"])


if __name__ == "__main__":
    unittest.main()
