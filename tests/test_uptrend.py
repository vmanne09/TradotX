import json
import tempfile
import unittest
from datetime import date, datetime, time as dtime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pandas as pd

import config
import database
import results
import uptrend


def _model(as_of="2026-11-23", proven=True, symbols=("AAA", "BBB", "CCC")):
    return {"as_of": as_of, "proven": proven, "beats_average": proven,
            "top": [{"symbol": s, "price": 100.0, "vol": 0.25, "odds": {"1 month": {"p_up": 0.6}}} for s in symbols]}


class RuleTests(unittest.TestCase):
    def test_stop_scales_with_volatility_and_is_clamped(self):
        self.assertAlmostEqual(uptrend.stop_pct(0.30), 2 * 0.30 * (21 / 252) ** 0.5, places=6)
        self.assertEqual(uptrend.stop_pct(0.05), config.UPTREND_STOP_MIN_PCT)
        self.assertEqual(uptrend.stop_pct(2.0), config.UPTREND_STOP_MAX_PCT)
        self.assertEqual(uptrend.stop_pct(float("nan")), config.UPTREND_STOP_MAX_PCT)

    def test_gate(self):
        today = date(2026, 11, 24)
        self.assertFalse(uptrend.gate(None, today)[0])
        self.assertTrue(uptrend.gate(_model(), today)[0])
        ok, why = uptrend.gate(_model(proven=False), today)
        self.assertFalse(ok)
        self.assertIn("average stock", why)
        ok, why = uptrend.gate(_model(as_of="2026-11-10"), today)
        self.assertFalse(ok)
        self.assertIn("days old", why)

    def test_candidates_keep_rank_and_skip_excluded(self):
        picks = uptrend.candidates(_model(), {"AAA"})
        self.assertEqual([(p["symbol"], p["rank"]) for p in picks], [("BBB", 2), ("CCC", 3)])

    def test_budget_splits_slots_and_respects_buying_power(self):
        self.assertEqual(uptrend.position_budget(1000, 1000),
                         round(1000 * config.UPTREND_BUDGET_FRACTION / config.UPTREND_MAX_POSITIONS, 2))
        self.assertEqual(uptrend.position_budget(1000, 50), 47.5)

    def test_exit_rules(self):
        due = date(2026, 12, 23)
        self.assertEqual(uptrend.exit_reason(89, 90, date(2026, 12, 1), due, dtime(10)), "STOP")
        self.assertIsNone(uptrend.exit_reason(95, 90, date(2026, 12, 1), due, dtime(10)))
        self.assertIsNone(uptrend.exit_reason(95, 90, due, due, dtime(10)))
        self.assertEqual(uptrend.exit_reason(95, 90, due, due, dtime(15, 45)), "HOLD_END")
        self.assertEqual(uptrend.exit_reason(95, 90, date(2026, 12, 24), due, dtime(9, 31)), "HOLD_END")

    def test_hold_end_uses_exchange_calendar(self):
        sessions = [date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 27), date(2026, 11, 30)]  # 26th closed
        self.assertEqual(uptrend.nth_session_after(date(2026, 11, 24), 2, sessions), date(2026, 11, 27))
        self.assertEqual(uptrend.nth_session_after(date(2026, 11, 20), 1), date(2026, 11, 23))  # weekday fallback


class FakeClient:
    """Just enough of alpaca TradingClient for one buy -> fill -> stop -> sell cycle."""

    def __init__(self):
        self.orders, self.positions, self.submitted = {}, {}, []

    def get_all_positions(self):
        return list(self.positions.values())

    def get_asset(self, sym):
        return SimpleNamespace(tradable=True, fractionable=True)

    def get_calendar(self, req):
        return [SimpleNamespace(date=d.date()) for d in pd.bdate_range("2026-11-23", periods=40)]

    def submit_order(self, req):
        oid = f"o{len(self.orders) + 1}"
        self.submitted.append(req)
        self.orders[oid] = SimpleNamespace(id=oid, status="new", filled_qty=0, filled_avg_price=None)
        return self.orders[oid]

    def close_position(self, sym):
        oid = f"o{len(self.orders) + 1}"
        self.orders[oid] = SimpleNamespace(id=oid, status="new", filled_qty=0, filled_avg_price=None)
        return self.orders[oid]

    def get_order_by_id(self, oid):
        return self.orders[oid]


class StrategyFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = mock.patch.object(database, "DB_NAME", str(self.tmp / "t.db"))
        self.db.start()
        self.model_path = self.tmp / "top.json"
        self.model_path.write_text(json.dumps(_model()), encoding="utf-8")
        self.client = FakeClient()
        self.logs = []
        self.s = uptrend.UptrendStrategy(self.client, None, self.logs.append, self.model_path)
        self.s._latest_price = lambda sym: 100.0
        self.account = SimpleNamespace(equity="1000", buying_power="1000", cash="1000")

    def tearDown(self):
        self.db.stop()

    def _clock(self, hh, mm, day=24):
        ts = pd.Timestamp(datetime(2026, 11, day, hh, mm), tz="America/New_York")
        return SimpleNamespace(is_open=True, timestamp=ts)

    def test_buy_fill_stop_sell(self):
        self.s.tick(self.account, self._clock(9, 40), True)
        self.assertEqual(self.client.submitted, [], "no buys before the entry time")

        self.s.tick(self.account, self._clock(10, 0), True)
        self.assertEqual(len(self.client.submitted), 1)
        self.assertEqual(self.client.submitted[0].symbol, "AAA")
        self.assertEqual(uptrend.owned_symbols(), {"AAA"})
        row = uptrend.rows()[0]
        self.assertEqual(row["exit_due"], pd.bdate_range("2026-11-24", periods=21)[-1].date().isoformat())

        # fill, then a price under the stop triggers a sale
        self.client.orders["o1"].status, self.client.orders["o1"].filled_qty = "filled", 1.0
        self.client.orders["o1"].filled_avg_price = 100.0
        self.client.positions["AAA"] = SimpleNamespace(symbol="AAA", current_price=80.0)
        self.s.tick(self.account, self._clock(10, 1), False)
        row = uptrend.rows()[0]
        self.assertEqual((row["status"], row["exit_reason"]), ("closing", "STOP"))

        self.client.orders[row["exit_order_id"]].status = "filled"
        self.client.orders[row["exit_order_id"]].filled_avg_price = 80.0
        self.client.orders[row["exit_order_id"]].filled_qty = 1.0
        del self.client.positions["AAA"]
        self.s.tick(self.account, self._clock(10, 2), False)
        row = uptrend.rows()[0]
        self.assertEqual(row["status"], "closed")
        self.assertAlmostEqual(row["realized_pl"], -20.0)
        self.assertEqual(uptrend.owned_symbols(), set())

    def test_no_buys_when_list_not_proven(self):
        self.model_path.write_text(json.dumps(_model(proven=False)), encoding="utf-8")
        self.s.tick(self.account, self._clock(10, 0), True)
        self.assertEqual(self.client.submitted, [])
        self.assertTrue(any("paused" in m for m in self.logs))

    def test_skips_names_already_held(self):
        self.client.positions["AAA"] = SimpleNamespace(symbol="AAA", current_price=100.0)
        self.s.tick(self.account, self._clock(10, 0), True)
        self.assertEqual(self.client.submitted[0].symbol, "BBB")


class ResultsTests(unittest.TestCase):
    def _orders(self):
        def o(sym, side, qty, px, t, cls="us_equity"):
            return {"id": f"{sym}{t}", "symbol": sym, "side": side, "filled_qty": str(qty), "filled_avg_price": str(px),
                    "filled_at": f"2026-11-{t}T15:00:00Z", "asset_class": cls}
        return results.orders_frame([
            o("AAA", "buy", 2, 100, 10), o("AAA", "buy", 2, 110, 11), o("AAA", "sell", 3, 120, 20),
            o("BBB", "sell", 1, 50, 12),                     # no prior buy -> skipped
            o("BTC/USD", "buy", 0.01, 90000, 13, "crypto"), o("BTC/USD", "sell", 0.01, 81000, 14, "crypto"),
            {"symbol": "CCC", "side": "buy", "filled_qty": "0", "filled_avg_price": None, "filled_at": None},
        ])

    def test_fifo_round_trips(self):
        trips = results.round_trips(self._orders())
        aaa = trips[trips["symbol"] == "AAA"].sort_values("entry")
        self.assertEqual(aaa["qty"].tolist(), [2, 1])
        self.assertEqual(aaa["pnl"].tolist(), [40.0, 10.0])
        self.assertNotIn("BBB", trips["symbol"].tolist())

    def test_labels_and_scorecard_vs_spy(self):
        trips = results.round_trips(self._orders())
        trips = results.label(trips, [{"symbol": "AAA", "entry_date": "2026-11-10"}], [])
        self.assertEqual(dict(zip(trips["symbol"], trips["strategy"]))["BTC/USD"], "Crypto")
        self.assertIn("Steady Uptrend", trips["strategy"].tolist())
        self.assertIn("Swing", trips["strategy"].tolist())  # the 11th lot wasn't an Uptrend buy
        spy = pd.Series([100.0, 101, 102, 105],
                        index=[date(2026, 11, d) for d in (10, 11, 14, 20)])
        trips = results.add_spy(trips, spy)
        first = trips[(trips["symbol"] == "AAA") & (trips["entry"] == 100)].iloc[0]
        self.assertAlmostEqual(first["spy_ret"], 0.05)
        card = results.scorecard(trips).set_index("Strategy")
        self.assertEqual(int(card.loc["All strategies", "Trades"]), 3)
        self.assertAlmostEqual(card.loc["Steady Uptrend", "Edge vs SPY"], 0.20 - 0.05)
        self.assertAlmostEqual(card.loc["Crypto", "Win rate"], 0.0)


if __name__ == "__main__":
    unittest.main()
