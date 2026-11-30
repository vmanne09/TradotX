import unittest

import numpy as np
import pandas as pd

from research import queue as q


def _prices(n=600, cols=30, seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2021-01-04", periods=n)
    rets = rng.normal(0.0004, 0.015, size=(n, cols))
    close = pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=idx, columns=[f"S{i}" for i in range(cols)])
    spy = pd.Series(400 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, n))), index=idx)
    return close, spy


class QueueMechanicsTests(unittest.TestCase):
    def test_periods_do_not_overlap_and_leave_room_for_the_lagged_exit(self):
        idx = pd.bdate_range("2021-01-04", periods=400)
        p = q.periods(idx, 5)
        self.assertEqual(p[0], idx[260])
        self.assertTrue(all((idx.get_loc(b) - idx.get_loc(a)) == 5 for a, b in zip(p, p[1:])))
        self.assertLessEqual(idx.get_loc(p[-1]) + 5 + q.LAG, len(idx) - 1)

    def test_buys_at_next_close_not_the_signal_close(self):
        close, spy = _prices()
        # a "perfect foresight" score that knows tomorrow's move must not get credit for it
        tomorrow = close.shift(-1) / close - 1
        cheat = q.run_picks(close, tomorrow, spy, 5)
        honest_window = (close.shift(-5 - q.LAG) / close.shift(-q.LAG) - 1)
        d = cheat["date"].iloc[0]
        picks = tomorrow.loc[d].nlargest(q.TOP_N).index
        self.assertAlmostEqual(cheat["ret"].iloc[0], honest_window.loc[d, picks].clip(-0.95, 3).mean() - q.COST)

    def test_timing_idea_is_cash_when_signal_off(self):
        close, spy = _prices()
        off = pd.Series(False, index=spy.index)
        t = q.run_timing(spy, off, 21)
        self.assertTrue((t["ret"] == 0).all())
        self.assertTrue((t["n"] == 0).all())

    def test_verdicts(self):
        base = {"periods": 40, "edge": 0.01, "edge_ci": [0.002, 0.02]}
        self.assertEqual(q.verdict(base, {"edge": 0.005})[0], "Beats SPY")
        self.assertEqual(q.verdict(base, {"edge": -0.005})[0], "Promising, unproven")  # development disagreed
        self.assertEqual(q.verdict({**base, "edge_ci": [-0.01, 0.02]}, {"edge": 0.01})[0], "Promising, unproven")
        self.assertEqual(q.verdict({**base, "edge": -0.002, "edge_ci": [-0.01, 0.005]})[0], "Doesn't beat SPY")
        self.assertEqual(q.verdict({"periods": 5})[0], "Not enough data")

    def test_every_ready_idea_evaluates_on_synthetic_data(self):
        close, spy = _prices()
        dv = close * 1e6
        f = q.feats(close, dv)
        for idea in q.IDEAS:
            if idea.status != "ready":
                continue
            r = q.evaluate(idea, close, f, spy)
            self.assertIn(r["status"], ("done", "failed"), idea.id)
            if r["status"] == "done":
                self.assertIn("edge", r["holdout"])
                self.assertTrue(r["curve"])

    def test_random_scores_do_not_beat_spy(self):
        close, spy = _prices(n=900, cols=60, seed=8)
        rng = np.random.default_rng(1)
        noise = pd.DataFrame(rng.normal(size=close.shape), index=close.index, columns=close.columns)
        p = q.run_picks(close, noise, spy, 5)
        h = q.score_periods(p.iloc[int(len(p) * q.DEV_SHARE):], 5)
        self.assertNotEqual(q.verdict(h, q.score_periods(p.iloc[:int(len(p) * q.DEV_SHARE)], 5))[0], "Beats SPY")


if __name__ == "__main__":
    unittest.main()
