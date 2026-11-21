import unittest
from datetime import datetime

import momentum
import scanner


def snap(price, prev_close, bid, ask, volume, vwap=None, high=None):
    return {
        "latestTrade": {"p": price},
        "latestQuote": {"bp": bid, "ap": ask},
        "dailyBar": {"c": price, "h": high or price, "v": volume, "vw": vwap or price},
        "prevDailyBar": {"c": prev_close},
    }


class ScannerFilterTests(unittest.TestCase):
    def test_common_stock_filter_drops_warrants_units_and_otc(self):
        ok = {"symbol": "ABCD", "name": "Abcd Inc. Common Stock", "exchange": "NASDAQ", "tradable": True}
        self.assertTrue(scanner.is_common_stock(ok))
        self.assertFalse(scanner.is_common_stock({**ok, "symbol": "PIIIW", "name": "P3 Holdings Warrant"}))
        self.assertFalse(scanner.is_common_stock({**ok, "symbol": "ABCDU", "name": "Abcd Acquisition Units"}))
        self.assertFalse(scanner.is_common_stock({**ok, "symbol": "SLND.WS"}))
        self.assertFalse(scanner.is_common_stock({**ok, "exchange": "OTC"}))
        self.assertFalse(scanner.is_common_stock({**ok, "tradable": False}))

    def test_etfs_and_depositary_warrants_excluded(self):
        base = {"exchange": "NASDAQ", "tradable": True}
        for sym, name in [("SQQQ", "ProShares UltraPro Short QQQ"), ("SOXS", "Direxion Daily Semiconductor Bear 3X ETF"),
                          ("IREZ", "Tradr 2X Short IREN Daily ETF"), ("QQQ", "Invesco QQQ Trust, Series 1"),
                          ("PSNYW", "Polestar Automotive Holding UK PLC Class C-1 ADS (ADW)")]:
            self.assertFalse(scanner.is_common_stock({**base, "symbol": sym, "name": name}), sym)
        self.assertTrue(scanner.is_common_stock({**base, "symbol": "GME", "name": "GameStop Corp. Class A"}))

    def test_stale_quote_defers_spread_check_to_entry(self):
        s = snap(20.0, 18.0, 19.0, 21.0, 10_000)
        s["latestQuote"]["t"] = "2026-11-20T21:00:00.007328645Z"
        c = scanner.candidate_from_snapshot("STALE", s)
        self.assertFalse(c.quote_fresh)
        self.assertTrue(scanner.passes_filters(c, equity=1000), c.reasons)

    def test_liquid_gapper_passes(self):
        # IEX volume 10k shares scales to ~400k full-market shares (~$8M traded)
        c = scanner.candidate_from_snapshot("GOOD", snap(20.0, 18.0, 19.98, 20.02, 10_000))
        self.assertAlmostEqual(c.gap_pct, 20 / 18 - 1)
        self.assertTrue(scanner.passes_filters(c, equity=1000), c.reasons)

    def test_rejections(self):
        cases = {
            "price<min": snap(1.5, 1.3, 1.49, 1.5, 1_000_000),
            "gap<min": snap(20.0, 19.8, 19.99, 20.01, 10_000),
            "gap>max": snap(51.0, 1.3, 50.99, 51.01, 10_000),
            "dollar-volume": snap(20.0, 18.0, 19.99, 20.01, 100),
            "spread": snap(20.0, 18.0, 19.5, 20.5, 10_000),
        }
        for reason, s in cases.items():
            c = scanner.candidate_from_snapshot("X", s)
            self.assertFalse(scanner.passes_filters(c, equity=1000))
            self.assertIn(reason, c.reasons)

    def test_price_ceiling_scales_with_small_equity(self):
        c = scanner.candidate_from_snapshot("PRICY", snap(250.0, 220.0, 249.9, 250.1, 10_000))
        self.assertFalse(scanner.passes_filters(c, equity=1000))
        self.assertIn("price>max", c.reasons)


class MomentumRuleTests(unittest.TestCase):
    def test_entry_setup_requires_vwap_and_near_high(self):
        self.assertTrue(momentum.is_entry_setup(price=21.0, vwap=20.5, day_high=21.1, prev_close=19.0))
        self.assertFalse(momentum.is_entry_setup(price=20.0, vwap=20.5, day_high=20.1, prev_close=18.0))  # below VWAP
        self.assertFalse(momentum.is_entry_setup(price=21.0, vwap=20.0, day_high=22.0, prev_close=19.0))  # faded off high
        self.assertFalse(momentum.is_entry_setup(price=19.2, vwap=19.0, day_high=19.2, prev_close=19.0))  # gap gone

    def test_plan_order_prices_marketable_limit_bracket(self):
        plan = momentum.plan_order(ask=20.0, equity=1000, buying_power=1000)
        self.assertEqual(plan["limit_price"], 20.04)
        self.assertEqual(plan["qty"], 12)  # $250 budget / 20.04
        self.assertLess(plan["stop_price"], plan["limit_price"])
        self.assertGreater(plan["take_profit"], plan["limit_price"])

    def test_plan_order_none_when_unaffordable(self):
        self.assertIsNone(momentum.plan_order(ask=300.0, equity=1000, buying_power=1000))

    def test_window(self):
        self.assertFalse(momentum.in_window(datetime(2026, 11, 23, 9, 31), "09:32", "11:00"))
        self.assertTrue(momentum.in_window(datetime(2026, 11, 23, 9, 32), "09:32", "11:00"))
        self.assertFalse(momentum.in_window(datetime(2026, 11, 23, 11, 0), "09:32", "11:00"))


if __name__ == "__main__":
    unittest.main()
