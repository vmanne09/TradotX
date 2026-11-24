import unittest

import numpy as np
import pandas as pd

from research import top_odds


class Under5ProfileTests(unittest.TestCase):
    def test_eligibility_is_decided_per_date(self):
        idx = pd.bdate_range("2024-01-01", periods=60).date
        close = pd.DataFrame({"A": np.r_[np.full(30, 3.0), np.full(30, 8.0)], "B": np.full(60, 0.5)}, index=idx)
        dv = pd.DataFrame(2_000_000.0, index=idx, columns=close.columns)
        ok = top_odds.eligibility(close, dv, top_odds.PROFILES["under5"])
        self.assertTrue(ok["A"].iloc[20:30].all())   # under $5 then
        self.assertFalse(ok["A"].iloc[30:].any())    # above $5 later: not eligible on those dates
        self.assertFalse(ok["B"].any())              # under $1: never eligible

    def test_backtest_respects_eligibility(self):
        rng = np.random.default_rng(5)
        n, k = 500, 160
        close = pd.DataFrame(3 * np.exp(np.cumsum(rng.normal(0.0002, 0.02, (n, k)), axis=0)),
                             index=pd.bdate_range("2022-01-03", periods=n).date, columns=[f"S{i}" for i in range(k)])
        elig = close.lt(5) & close.ge(1)
        f = top_odds.features(close)
        bt = top_odds.backtest(close, f, "M3", cost=0.005, elig=elig, min_universe=20)
        self.assertFalse(bt.empty)
        sc = top_odds.scores(f, "M3", elig)
        self.assertTrue(sc.where(~elig).isna().all().all())

    def test_profiles_write_separate_files(self):
        outs = {p.out.name for p in top_odds.PROFILES.values()}
        self.assertEqual(outs, {"top_odds.json", "top_odds_under5.json"})


if __name__ == "__main__":
    unittest.main()
