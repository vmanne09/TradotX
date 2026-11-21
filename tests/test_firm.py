import unittest

import numpy as np
import pandas as pd

from firm import synthetic
from firm.agents.compliance import ComplianceOfficer
from firm.agents.risk import RiskManager
from firm.agents.strategies import ORBStrategist
from firm.backtest import run_backtest
from firm.firm import TradingFirm
from firm.ledger import Ledger
from firm.models import AccountSnapshot, DayState, Signal
from firm.settings import FirmSettings
from firm.sim import FrameDataProvider, SimBroker

TZ = "America/New_York"
DATE = "2026-11-02"


def breakout_day(date=DATE, vol_mult=4.0):
    """Range 100-101 for 15 min, drift, then breakout bar #6 (10:00) with volume, then trend up."""
    path = [100.5, 100.2, 100.8,  # 9:30-9:45 opening range (with wicks ~100.0-101.0)
            100.6, 100.7, 100.9,  # 9:45-10:00 quiet
            101.3,                # 10:00 bar closes above range high on volume
            101.6, 101.9, 102.3, 102.8, 103.2, 103.6, 104.0]
    return synthetic.make_day(date, 100.4, path, base_vol=50_000, vol_spikes={6: vol_mult}, wick=0.002)


def flat_history(symbol_px=100.0, days=10, end=DATE):
    idx = pd.bdate_range(end=pd.Timestamp(end) - pd.Timedelta(days=1), periods=days)
    rng = np.random.default_rng(1)
    close = symbol_px * (1 + rng.normal(0, 0.02, days)).cumprod()
    return pd.DataFrame({"open": close, "high": close * 1.025, "low": close * 0.975, "close": close,
                         "volume": 5_000_000.0}, index=idx)


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.s = FirmSettings()
        self.open = pd.Timestamp(f"{DATE} 09:30", tz=TZ)

    def test_orb_fires_on_volume_breakout(self):
        bars = breakout_day().iloc[:7]          # up to and including the 10:00 bar
        sig = ORBStrategist(self.s).evaluate("TEST", bars, self.open)
        self.assertIsNotNone(sig)
        self.assertLess(sig.stop, sig.entry)
        self.assertEqual(sig.bar_time, bars.index[-1])

    def test_orb_ignores_breakout_without_volume(self):
        bars = breakout_day(vol_mult=1.0).iloc[:7]
        self.assertIsNone(ORBStrategist(self.s).evaluate("TEST", bars, self.open))

    def test_orb_does_not_refire_after_breakout(self):
        bars = breakout_day().iloc[:9]
        self.assertIsNone(ORBStrategist(self.s).evaluate("TEST", bars, self.open))


class RiskTests(unittest.TestCase):
    def setUp(self):
        self.s = FirmSettings()
        self.risk = RiskManager(self.s)
        self.acct = AccountSnapshot(equity=1000, cash=1000, buying_power=1000)

    def _sig(self, entry=50.0, stop=49.0):
        return Signal("ABC", "orb", entry, stop, 1.0, pd.Timestamp(f"{DATE} 10:00", tz=TZ))

    def test_size_by_one_percent_risk(self):
        day = DayState(DATE, 1000)
        rev = self.risk.size(self._sig(), self.acct, day, 0)
        self.assertTrue(rev.approved)
        self.assertEqual(rev.ticket.qty, 10)            # $10 risk / $1 per share, also 50% cap = 10
        self.assertAlmostEqual(rev.ticket.target, 52.0)  # 2R

    def test_position_cap_limits_size(self):
        day = DayState(DATE, 1000)
        rev = self.risk.size(self._sig(50.0, 49.8), self.acct, day, 0)  # $0.20 risk -> 50 sh by risk
        self.assertEqual(rev.ticket.qty, 10)                             # capped at 50% of equity

    def test_cash_account_blocks_reuse_of_unsettled_funds(self):
        day = DayState(DATE, 1000, buy_notional_used=980)
        rev = self.risk.size(self._sig(), self.acct, day, 0)
        self.assertFalse(rev.approved)

    def test_daily_loss_limit_halts(self):
        day = DayState(DATE, 1000)
        ok, reason = self.risk.day_gate(day, 979)
        self.assertFalse(ok)
        self.assertTrue(day.halted)
        self.assertIn("loss limit", reason)

    def test_daily_goal_locks_day(self):
        day = DayState(DATE, 1000)
        ok, reason = self.risk.day_gate(day, 1050)
        self.assertFalse(ok)
        self.assertIn("goal", reason)

    def test_consecutive_losses_halt(self):
        day = DayState(DATE, 1000, consecutive_losses=3)
        self.assertFalse(self.risk.day_gate(day, 995)[0])

    def test_never_risks_beyond_remaining_daily_budget(self):
        day = DayState(DATE, 1000)
        acct = AccountSnapshot(equity=985, cash=985, buying_power=985)  # already -1.5%, $5 left
        rev = self.risk.size(self._sig(), acct, day, 0)
        self.assertLessEqual(rev.ticket.risk_dollars, 5.0)


class ComplianceTests(unittest.TestCase):
    def setUp(self):
        self.s = FirmSettings()
        self.c = ComplianceOfficer(self.s)
        self.acct = AccountSnapshot(1000, 1000, 1000)

    def _review(self, symbol="ABC", t="10:30", day=None):
        sig = Signal(symbol, "orb", 50, 49, 1, pd.Timestamp(f"{DATE} {t}", tz=TZ))
        return self.c.review(sig, self.acct, day or DayState(DATE, 1000), pd.Timestamp(f"{DATE} {t}", tz=TZ), True)

    def test_blacklist(self):
        self.assertFalse(self._review("CAT").approved)

    def test_entry_window(self):
        self.assertFalse(self._review(t="09:40").approved)
        self.assertFalse(self._review(t="15:05").approved)
        self.assertTrue(self._review(t="10:30").approved)

    def test_same_setup_once_per_day(self):
        day = DayState(DATE, 1000, traded_setups=["ABC:orb"])
        self.assertFalse(self._review(day=day).approved)


class LedgerTests(unittest.TestCase):
    def test_day_state_survives_restart(self):
        import os, tempfile
        path = os.path.join(tempfile.mkdtemp(), "l.db")
        l1 = Ledger(path)
        day = l1.get_or_create_day(DATE, 1000)
        day.halted, day.halt_reason, day.consecutive_losses = True, "loss limit", 2
        l1.save_day(day)
        l1.close()
        day2 = Ledger(path).get_or_create_day(DATE, 1234)   # equity changed; start must not reset
        self.assertEqual(day2.start_equity, 1000)
        self.assertTrue(day2.halted)
        self.assertEqual(day2.consecutive_losses, 2)


class FirmEndToEndTests(unittest.TestCase):
    def _data(self):
        intraday = {"TEST": breakout_day()}
        daily = {"TEST": flat_history()}
        return FrameDataProvider(intraday, daily)

    def test_backtest_buys_breakout_fills_next_bar_and_flattens(self):
        data = self._data()
        s = FirmSettings(use_market_filter=False, enable_vwap_reclaim=False)
        res = run_backtest(data, s)
        trades = res["trades"]
        self.assertEqual(len(trades), 1)
        t = trades[0]
        next_bar_open = float(data.session_bars("TEST", DATE).iloc[7]["open"])
        self.assertAlmostEqual(t["entry"], next_bar_open * (1 + s.slippage_pct), places=6)  # no look-ahead
        self.assertIn(t["reason"], {"target", "eod_flatten"})
        self.assertGreater(t["pnl"], 0)

    def test_dry_run_sends_no_orders(self):
        data = self._data()
        s = FirmSettings(use_market_filter=False, live_trading=False)
        broker = SimBroker(s, data, 1000)
        firm = TradingFirm(s, broker, data, Ledger(":memory:"), verbose=False)
        bar = pd.Timedelta(minutes=5)
        for ts in data.session_bars("TEST", DATE).index:
            broker.on_bar(ts, DATE)
            firm.run_cycle(ts + bar)
        self.assertEqual(broker.all_closed, [])
        self.assertEqual(broker.positions, {})

    def test_random_walk_has_no_edge(self):
        """Sanity check against look-ahead bias: pure noise must not look profitable."""
        dates = synthetic.business_days("2026-09-01", 25)
        intraday = {f"R{i}": synthetic.random_days(i, dates, 30 + 5 * i) for i in range(5)}
        res = run_backtest(FrameDataProvider(intraday), FirmSettings(use_market_filter=False))
        card = res["scorecard"]
        self.assertLess(card.get("profit_factor", 0), 2.0)
        self.assertGreater(card["max_drawdown_pct"], -10.0)   # risk limits contain the damage


if __name__ == "__main__":
    unittest.main()
