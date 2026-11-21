import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

import config
import momentum
from research import momentum_replay as mr
from research import stats


def minute_bars(rows, start="2026-11-20 09:30"):
    """rows: list of (open, high, low, close, volume)."""
    ts = pd.date_range(start, periods=len(rows), freq="1min", tz="America/New_York")
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"])
    df["timestamp"], df["vwap"] = ts, df["close"]
    return mr.prepare_symbol_day(df)


class ExitSimulationTests(unittest.TestCase):
    def test_target_hit(self):
        b = minute_bars([(10, 10, 10, 10, 1000), (10, 10.5, 9.95, 10.4, 1000)])
        px, _, reason = mr.simulate_exit(b, 1, 10.0, mr.Costs())
        self.assertEqual(reason, "TARGET")
        self.assertAlmostEqual(px, 10.4)

    def test_stop_wins_when_both_touched_in_one_bar(self):
        b = minute_bars([(10, 10, 10, 10, 1000), (10, 10.5, 9.7, 10.0, 1000)])
        _, _, reason = mr.simulate_exit(b, 1, 10.0, mr.Costs())
        self.assertEqual(reason, "STOP")

    def test_breakeven_after_trigger(self):
        b = minute_bars([(10, 10, 10, 10, 1000), (10, 10.25, 10, 10.2, 1000), (10.1, 10.1, 9.99, 10.0, 1000)])
        px, _, reason = mr.simulate_exit(b, 1, 10.0, mr.Costs())
        self.assertEqual(reason, "BREAKEVEN")
        self.assertLess(px, 10.0)  # slippage on the exit

    def test_qualifies_mirrors_live_rules(self):
        b = minute_bars([(10.5, 10.6, 10.4, 10.5, 200_000)])
        row = next(b.itertuples(index=False))
        self.assertTrue(mr.qualifies(row, prev_close=10.0, max_price=200))       # +5% gap, at VWAP and HOD
        self.assertFalse(mr.qualifies(row, prev_close=10.4, max_price=200))      # gap too small
        self.assertFalse(mr.qualifies(row, prev_close=10.0, max_price=5))        # over the price cap


class VariantRuleTests(unittest.TestCase):
    def test_atr_stop_sizes_with_volatility_and_is_clamped(self):
        p = mr.Params(stop_mode="atr", stop_atr_mult=0.6)
        self.assertAlmostEqual(mr.stop_distance(p, 0.05), 0.03)
        self.assertEqual(mr.stop_distance(p, 0.001), 0.01)    # floor
        self.assertEqual(mr.stop_distance(p, 0.5), 0.08)      # cap
        self.assertEqual(mr.stop_distance(mr.Params(), 0.05), config.MOMENTUM_STOP_PCT)

    def test_r_multiple_target(self):
        p = mr.Params(stop_mode="atr", stop_atr_mult=0.6, target_r=2.0)
        b = minute_bars([(10, 10, 10, 10, 1000), (10, 10.7, 9.9, 10.6, 1000)])
        px, _, reason = mr.simulate_exit(b, 1, 10.0, mr.Costs(), p, atr_pct=0.05)  # stop 3% -> target +6%
        self.assertEqual(reason, "TARGET")
        self.assertAlmostEqual(px, 10.6)

    def test_orb_and_market_filters(self):
        b = minute_bars([(10.5, 10.6, 10.4, 10.5, 200_000)])
        row = next(b.itertuples(index=False))
        self.assertFalse(mr.qualifies(row, 10.0, 200, mr.Params(orb_minutes=15), or_high=10.55))
        self.assertTrue(mr.qualifies(row, 10.0, 200, mr.Params(orb_minutes=15), or_high=10.45))
        self.assertFalse(mr.qualifies(row, 10.0, 200, mr.Params(spy_min=0.0), spy_change=-0.004))
        self.assertTrue(mr.qualifies(row, 10.0, 200, mr.Params(spy_min=0.0), spy_change=0.002))


class StatsTests(unittest.TestCase):
    def trades(self, n=1500, seed=1):
        rng = np.random.default_rng(seed)
        gap = rng.uniform(0.04, 0.3, n)
        ret = np.where(gap > 0.15, 0.01, -0.005) + rng.normal(0, 0.002, n)
        return pd.DataFrame({"filled": True, "gap": gap, "minutes": rng.uniform(2, 90, n), "ret": ret,
                             "date": pd.date_range("2026-01-01", periods=n, freq="D").date,
                             "entry_time": pd.date_range("2026-01-01", periods=n, freq="D")})

    def test_summary_and_confidence_interval(self):
        s = stats.summarize(pd.DataFrame({"ret": [0.02, -0.01, 0.03, -0.01]}))
        self.assertEqual(s["trades"], 4)
        self.assertAlmostEqual(s["ev"], 0.0075)
        self.assertLessEqual(s["ev_ci90"][0], s["ev"])
        self.assertGreaterEqual(s["ev_ci90"][1], s["ev"])

    def test_model_separates_good_and_bad_buckets_and_shrinks(self):
        m = stats.build_ev_model(self.trades())
        good, n_good = stats.model_ev(m, {"gap": 0.2, "minutes": 30})
        bad, _ = stats.model_ev(m, {"gap": 0.05, "minutes": 30})
        self.assertGreater(good, 0)
        self.assertLess(bad, 0)
        raw = m["buckets"][stats.bucket_key({"gap": 0.2, "minutes": 30})]["raw_ev"]
        self.assertLess(abs(good - m["overall_ev"]), abs(raw - m["overall_ev"]) + 1e-12)  # pulled toward mean
        self.assertGreater(n_good, 0)

    def test_unseen_bucket_falls_back_to_overall(self):
        m = stats.build_ev_model(self.trades())
        m["buckets"] = {}
        self.assertEqual(stats.model_ev(m, {"gap": 0.2, "minutes": 30}), (m["overall_ev"], 0))

    def test_walk_forward_filter_improves_on_synthetic_edge(self):
        wf = stats.walk_forward(self.trades(), min_ev=0.0)
        self.assertGreater(wf["test_filtered"]["ev"], wf["test_all"]["ev"])


class LiveEVFilterTests(unittest.TestCase):
    def test_filter_blocks_negative_buckets_and_is_off_without_model(self):
        f = momentum.EVFilter()
        with tempfile.TemporaryDirectory() as d:
            f.PATH = Path(d) / "momentum_ev.json"
            self.assertEqual(f.check(0.05, 10), (True, None, 0))  # no model -> off
            model = stats.build_ev_model(StatsTests().trades())
            f.PATH.write_text(json.dumps(model))
            ok_bad, ev_bad, _ = f.check(0.05, 30)
            ok_good, ev_good, _ = f.check(0.2, 30)
            self.assertFalse(ok_bad)
            self.assertTrue(ok_good)
            self.assertLess(ev_bad, config.MOMENTUM_MIN_EV_PCT)


if __name__ == "__main__":
    unittest.main()
