import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pandas as pd

import config
import database
import engine
import momentum
import probes
import results


class _DBTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = mock.patch.object(database, "DB_NAME", str(self.tmp / "t.db"))
        self.db.start()
        probes._CACHE.clear()

    def tearDown(self):
        self.db.stop()
        probes._CACHE.clear()


class DecideTests(unittest.TestCase):
    def test_goal_cap_and_counts(self):
        eq = 1000.0
        goal, cap = eq * config.PROBE_DAILY_GOAL_PCT, eq * config.PROBE_DAILY_LOSS_PCT
        self.assertTrue(probes.decide("swing", 0, eq, {})[0])
        ok, why = probes.decide("swing", goal, eq, {})
        self.assertFalse(ok)
        self.assertIn("goal", why)
        ok, why = probes.decide("momentum", -cap, eq, {})
        self.assertFalse(ok)
        self.assertIn("loss cap", why)
        self.assertFalse(probes.decide("momentum", 0, eq, {"momentum": config.PROBE_MAX_PER_DAY})[0])
        self.assertTrue(probes.decide("swing", 0, eq, {"momentum": config.PROBE_MAX_PER_DAY})[0])  # per agent
        self.assertFalse(probes.decide("swing", 0, eq, {}, open_swing=config.PROBE_MAX_OPEN_SWING)[0])
        with mock.patch.object(config, "PROBES_ENABLED", False):
            self.assertFalse(probes.decide("swing", 0, eq, {})[0])

    def test_budget(self):
        self.assertEqual(probes.budget(1000), 1000 * config.PROBE_TRADE_FRACTION)


class PnlTests(_DBTest):
    def _orders(self):
        def o(sym, side, qty, px, ts):
            return {"id": f"{sym}{ts}", "symbol": sym, "side": side, "filled_qty": str(qty),
                    "filled_avg_price": str(px), "filled_at": ts, "asset_class": "us_equity"}
        return results.orders_frame([
            o("AAA", "buy", 10, 20.0, "2026-11-30T15:00:00Z"), o("AAA", "sell", 10, 21.0, "2026-11-30T17:00:00Z"),
            o("BBB", "buy", 5, 50.0, "2026-11-30T15:30:00Z"),
        ])

    def test_realized_unrealized_and_today(self):
        probes.record("momentum", "AAA", "o1", 20.0, 10, "EV filter", expected_ret=-0.003, today="2026-11-30")
        probes.record("swing", "BBB", "o2", 50.0, 5, "market stress", today="2026-11-30")
        probes.record("swing", "CCC", "o3", 10.0, 3, "market stress", today="2026-11-30")  # not filled yet
        table = probes.pnl_for(probes.rows(), self._orders(), {"BBB": {"qty": "5", "unrealized_pl": "-4.5"}})
        by = table.set_index("symbol")
        self.assertEqual((by.loc["AAA", "status"], by.loc["AAA", "pnl"]), ("closed", 10.0))
        self.assertAlmostEqual(by.loc["AAA", "ret"], 0.05)
        self.assertEqual((by.loc["BBB", "status"], by.loc["BBB", "pnl"]), ("open", -4.5))
        self.assertEqual(by.loc["CCC", "status"], "pending")
        self.assertAlmostEqual(probes.today_pnl(table, "2026-11-30"), 5.5)
        self.assertEqual(probes.today_pnl(table, "2026-12-01"), 0.0)

    def test_status_without_probes_needs_no_broker(self):
        st = probes.status(None, 1000, held_symbols={"XYZ"}, today="2026-11-30")
        self.assertTrue(st["allow"]["swing"][0] and st["allow"]["momentum"][0])
        self.assertEqual(st["used"], {"swing": 0, "momentum": 0})

    def test_scorecard_labels_probes_separately(self):
        probes.record("momentum", "AAA", "o1", 20.0, 10, "EV filter", today="2026-11-30")
        trips = results.label(results.round_trips(self._orders()), [], [{"symbol": "AAA", "trade_date": "2026-11-30"}],
                              probes.rows())
        self.assertEqual(trips.loc[trips["symbol"] == "AAA", "strategy"].iloc[0], "Probe · Momentum")


class SwingSizingTests(unittest.TestCase):
    def test_max_notional_caps_shares(self):
        account = SimpleNamespace(cash="50000", buying_power="50000", equity="50000", daytrade_count=0,
                                  pattern_day_trader=False, trading_blocked=False, account_blocked=False,
                                  trade_suspended_by_user=False)
        clock = SimpleNamespace(is_open=True)
        full = engine.calculate_order_plan("AAPL", 100.0, 2.0, account, clock)
        capped = engine.calculate_order_plan("AAPL", 100.0, 2.0, account, clock, max_notional=250)
        self.assertEqual(capped["qty"], min(full["qty"], 2))
        self.assertIsNone(engine.calculate_order_plan("AAPL", 400.0, 2.0, account, clock, max_notional=250))


class FakeStream:
    def get(self, sym, max_age):
        return {"last": 10.5, "bid": 10.49, "ask": 10.5, "age_ms": 120}

    def set_symbols(self, syms):
        pass


class FakeClient:
    def __init__(self):
        self.submitted = []

    def submit_order(self, req):
        self.submitted.append(req)
        return SimpleNamespace(id=f"m{len(self.submitted)}")


class MomentumProbeTests(_DBTest):
    def setUp(self):
        super().setUp()
        database.initialize_database()  # the shared trades log the momentum entry writes to
        self.client = FakeClient()
        self.s = momentum.MomentumStrategy(self.client, None, FakeStream(), lambda m: None, [])
        self.s.ev_filter = SimpleNamespace(check=lambda gap, minutes: (False, -0.004, 50), any_allowed=lambda: False)
        self.s.shortlist = [SimpleNamespace(symbol="ZZZ", day_high=10.5, vwap=10.2, prev_close=10.0)]
        self.account = SimpleNamespace(equity="1000", buying_power="1000", cash="1000")
        self.now = pd.Timestamp(datetime(2026, 11, 30, 9, 45), tz="America/New_York")

    def test_ev_blocked_setup_goes_through_once_as_probe(self):
        self.s._probe_ok = False
        self.s._try_entries(self.account, "2026-11-30", self.now)
        self.assertEqual(self.client.submitted, [], "blocked and no probe available")

        self.s._probe_ok = True
        self.s._try_entries(self.account, "2026-11-30", self.now)
        self.assertEqual(len(self.client.submitted), 1)
        limit = self.client.submitted[0].limit_price
        self.assertEqual(self.client.submitted[0].qty, int(probes.budget(1000) // limit))
        rows = probes.rows()
        self.assertEqual((rows[0]["strategy"], rows[0]["symbol"], rows[0]["expected_ret"]), ("momentum", "ZZZ", -0.004))
        self.assertFalse(self.s._probe_ok, "probe used up for the day")
        self.assertTrue(self.s.can_trade() is False)


if __name__ == "__main__":
    unittest.main()
