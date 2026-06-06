import pandas as pd
import unittest

import backtest


class BacktestWeeklyTargetTests(unittest.TestCase):
    def test_weekly_target_summary_flags_weeks_below_100(self):
        df = pd.DataFrame([
            {"week_label": "2026-05-25/2026-05-31", "weekly_return_pct": 0.05, "weekly_dollar_pnl": 80.0, "trades": 1},
            {"week_label": "2026-06-01/2026-06-07", "weekly_return_pct": 0.10, "weekly_dollar_pnl": 120.0, "trades": 2},
        ])

        summary = backtest.build_weekly_target_summary(df, target_weekly_pnl=100.0)

        self.assertEqual(summary[0]['weekly_target_met'], False)
        self.assertEqual(summary[0]['weekly_target_gap'], 20.0)
        self.assertEqual(summary[1]['weekly_target_met'], True)
        self.assertEqual(summary[1]['weekly_target_gap'], 0.0)


if __name__ == "__main__":
    unittest.main()
