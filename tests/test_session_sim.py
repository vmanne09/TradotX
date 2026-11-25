import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import pandas as pd

import config
import database
import session_sim


def _replay(rows):
    return pd.DataFrame(rows)


class SessionSimTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = mock.patch.object(database, "DB_NAME", str(self.tmp / "t.db"))
        self.db.start()

    def tearDown(self):
        self.db.stop()

    def test_sizing_matches_live_momentum(self):
        self.assertEqual(session_sim.shares_for(10.0, 1000), int(1000 * config.MOMENTUM_BUDGET_FRACTION // 10))
        self.assertEqual(session_sim.shares_for(0, 1000), 0)
        self.assertEqual(session_sim.shares_for(5000, 1000), 0)  # can't afford one share

    def test_rows_skip_unfilled_and_price_dollars(self):
        t = pd.Timestamp("2026-11-24 10:05", tz="America/New_York")
        out = session_sim.to_rows({
            "S1": _replay([
                {"date": date(2026, 11, 24), "symbol": "AAA", "filled": True, "entry_time": t, "exit_time": t,
                 "entry": 10.0, "exit": 10.4, "reason": "TARGET", "ret": 0.04, "gap": 0.06},
                {"date": date(2026, 11, 24), "symbol": "BBB", "filled": False, "entry_time": t, "gap": 0.05},
            ]),
            "S2": pd.DataFrame(),
        }, equity=1000)
        self.assertEqual(len(out), 1)
        n = session_sim.shares_for(10.0, 1000)
        self.assertEqual(out[0]["shares"], n)
        self.assertAlmostEqual(out[0]["pnl"], round(n * 0.4, 2))

    def test_save_records_empty_days_and_summary(self):
        rows = [{"day": "2026-11-23", "session": "S1", "symbol": "AAA", "entry_time": "x", "exit_time": "y",
                 "entry": 10, "exit": 11, "shares": 10, "reason": "TARGET", "ret": 0.1, "pnl": 10.0, "gap": 0.05},
                {"day": "2026-11-23", "session": "S3", "symbol": "BBB", "entry_time": "x", "exit_time": "y",
                 "entry": 10, "exit": 9.5, "shares": 10, "reason": "STOP", "ret": -0.05, "pnl": -5.0, "gap": 0.05}]
        session_sim.save(rows, [date(2026, 11, 23), date(2026, 11, 24)], 1000)
        days = session_sim.days()
        self.assertEqual(days["day"].tolist(), ["2026-11-23", "2026-11-24"])
        self.assertEqual(days["pnl"].tolist(), [5.0, 0.0])
        card = session_sim.summary(session_sim.trades(), days).set_index("Session")
        self.assertEqual(card.loc["4 sessions", "Trades"], 2)
        self.assertAlmostEqual(card.loc["4 sessions", "Avg $ per day"], 2.5)
        self.assertEqual(card.loc["Morning", "Green days"], 1)
        self.assertAlmostEqual(card.loc["Midday", "Worst day"], -5.0)
        self.assertEqual(card.loc["Afternoon", "Trades"], 0)
        # re-saving a day replaces it instead of duplicating
        session_sim.save(rows[:1], [date(2026, 11, 23)], 1000)
        self.assertEqual(len(session_sim.trades("2026-11-23")), 1)

    def test_ready_day_waits_for_final_bars(self):
        before = pd.Timestamp("2026-11-24 16:00", tz="America/New_York")
        after = pd.Timestamp("2026-11-24 16:25", tz="America/New_York")
        self.assertEqual(session_sim.latest_ready_day(before), date(2026, 11, 23))
        self.assertEqual(session_sim.latest_ready_day(after), date(2026, 11, 24))

    def test_empty_database_reads_as_empty(self):
        self.assertTrue(session_sim.days().empty)
        self.assertTrue(session_sim.trades().empty)


if __name__ == "__main__":
    unittest.main()
