import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pandas as pd

import config
import database
import reversal

SESSIONS = [d.date() for d in pd.bdate_range("2026-11-16", "2026-12-31") if d.date() != date(2026, 11, 26)]


def _picks(as_of="2026-11-27", syms=("AAA", "BBB", "CCC")):
    return {"as_of": as_of, "picks": [{"symbol": s, "r5": -0.08, "price": 50.0} for s in syms]}


def _research(edge=0.0115):
    return {"ideas": [{"id": "Q1", "holdout": {"edge": edge}}]}


class RuleTests(unittest.TestCase):
    def test_gate(self):
        today = date(2026, 11, 30)  # Monday; previous session Friday the 27th
        self.assertTrue(reversal.gate(_picks(), _research(), today, SESSIONS)[0])
        ok, why = reversal.gate(_picks(as_of="2026-11-25"), _research(), today, SESSIONS)
        self.assertFalse(ok)
        self.assertIn("expected 2026-11-27", why)
        ok, why = reversal.gate(_picks(), _research(edge=-0.002), today, SESSIONS)
        self.assertFalse(ok)
        self.assertIn("negative", why)
        self.assertFalse(reversal.gate(None, _research(), today, SESSIONS)[0])
        self.assertFalse(reversal.gate(_picks(), None, today, SESSIONS)[0])
        self.assertEqual(reversal.previous_session(date(2026, 11, 27), SESSIONS), date(2026, 11, 25))  # Thanksgiving

    def test_window_budget_choose_and_exit_day(self):
        self.assertFalse(reversal.in_window(datetime(2026, 11, 30, 15, 44).time()))
        self.assertTrue(reversal.in_window(datetime(2026, 11, 30, 15, 50).time()))
        self.assertFalse(reversal.in_window(datetime(2026, 11, 30, 15, 58).time()))
        self.assertEqual(reversal.basket_budget(1000, 1000, 10), round(1000 * config.REVERSAL_BUDGET_FRACTION / 10, 2))
        self.assertEqual(reversal.basket_budget(1000, 100, 10), 9.5)
        chosen = reversal.choose(_picks(syms=("AAA", "BBB", "CCC", "DDD"))["picks"], {"BBB"}, 2)
        self.assertEqual([(c["symbol"], c["rank"]) for c in chosen], [("AAA", 1), ("CCC", 3)])
        self.assertEqual(reversal.nth_session_after(date(2026, 11, 23), 5, SESSIONS), date(2026, 12, 1))

    def test_basket_scoring_vs_spy(self):
        rows = [{"basket": "2026-11-30", "symbol": s, "status": "closed", "fill_price": 10.0, "qty": 2.0,
                 "exit_price": px, "exit_due": "2026-12-07", "spy_entry": 600.0, "spy_exit": 606.0}
                for s, px in (("AAA", 11.0), ("BBB", 9.5))]
        b = reversal.baskets(rows).iloc[0]
        self.assertAlmostEqual(b["ret"], (22 + 19) / 40 - 1)
        self.assertAlmostEqual(b["spy"], 0.01)
        self.assertAlmostEqual(b["edge"], (41 / 40 - 1) - 0.01)
        open_rows = [{**r, "status": "open", "exit_price": None, "value_now": 21.0} for r in rows]
        ob = reversal.baskets(open_rows).iloc[0]
        self.assertEqual(ob["status"], "open")
        self.assertIsNone(ob["edge"])
        self.assertAlmostEqual(ob["value"], 42.0)


class FakeClient:
    def __init__(self):
        self.orders, self.positions, self.submitted = {}, {}, []

    def get_all_positions(self):
        return list(self.positions.values())

    def get_asset(self, sym):
        return SimpleNamespace(tradable=True, fractionable=True)

    def get_calendar(self, req):
        return [SimpleNamespace(date=d) for d in SESSIONS]

    def _new(self):
        oid = f"o{len(self.orders) + 1}"
        self.orders[oid] = SimpleNamespace(id=oid, status="new", filled_qty=0, filled_avg_price=None)
        return self.orders[oid]

    def submit_order(self, req):
        self.submitted.append(req)
        return self._new()

    def close_position(self, sym):
        return self._new()

    def get_order_by_id(self, oid):
        return self.orders[oid]


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(database, "DB_NAME", str(self.tmp / "t.db")),
                        mock.patch.object(reversal, "PICKS_PATH", self.tmp / "picks.json"),
                        mock.patch.object(reversal, "QUEUE_PATH", self.tmp / "queue.json")]
        for p in self.patches:
            p.start()
        reversal.PICKS_PATH.write_text(json.dumps(_picks()), encoding="utf-8")
        reversal.QUEUE_PATH.write_text(json.dumps(_research()), encoding="utf-8")
        self.client = FakeClient()
        self.s = reversal.ReversalStrategy(self.client, None, lambda m: None)
        self.s._latest_price = lambda sym: 600.0 if sym == "SPY" else 50.0
        self.account = SimpleNamespace(equity="1000", buying_power="1000", cash="1000")

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def _clock(self, day, hh, mm):
        return SimpleNamespace(is_open=True, timestamp=pd.Timestamp(datetime(2026, 11, day, hh, mm), tz="America/New_York"))

    def test_buy_hold_sell_cycle(self):
        self.s.tick(self.account, self._clock(30, 15, 30), True)
        self.assertEqual(self.client.submitted, [], "no buys before the window")
        self.s.tick(self.account, self._clock(30, 15, 46), True)
        self.assertEqual([r.symbol for r in self.client.submitted], ["AAA", "BBB", "CCC"])
        rows = reversal.rows()
        self.assertEqual({r["exit_due"] for r in rows}, {"2026-12-07"})
        self.assertEqual(reversal.owned_symbols(), {"AAA", "BBB", "CCC"})
        for o in self.client.orders.values():
            o.status, o.filled_qty, o.filled_avg_price = "filled", 0.5, 50.0
        self.s.tick(self.account, self._clock(30, 15, 47), True)
        self.assertEqual(len(self.client.submitted), 3, "one basket at a time")
        self.assertTrue(all(r["status"] == "open" for r in reversal.rows()))
        # exit day
        clock = SimpleNamespace(is_open=True, timestamp=pd.Timestamp(datetime(2026, 12, 7, 15, 50), tz="America/New_York"))
        self.s.tick(self.account, clock, True)
        self.assertTrue(all(r["status"] == "closing" for r in reversal.rows()))
        for r in reversal.rows():
            o = self.client.orders[r["exit_order_id"]]
            o.status, o.filled_qty, o.filled_avg_price = "filled", 0.5, 55.0
        self.s._manage_orders()
        b = reversal.baskets(reversal.rows()).iloc[0]
        self.assertAlmostEqual(b["ret"], 0.10)
        self.assertEqual(reversal.owned_symbols(), set())

    def test_paused_when_edge_negative_or_governor_blocks(self):
        self.s.tick(self.account, self._clock(30, 15, 46), False)
        self.assertEqual(self.client.submitted, [])
        reversal.QUEUE_PATH.write_text(json.dumps(_research(edge=-0.01)), encoding="utf-8")
        self.s.tick(self.account, self._clock(30, 15, 46), True)
        self.assertEqual(self.client.submitted, [])

    def test_skips_names_other_strategies_hold(self):
        self.client.positions["AAA"] = SimpleNamespace(symbol="AAA")
        self.s.tick(self.account, self._clock(30, 15, 46), True)
        self.assertEqual([r.symbol for r in self.client.submitted], ["BBB", "CCC"])


if __name__ == "__main__":
    unittest.main()
