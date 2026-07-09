import unittest
from types import SimpleNamespace

import engine


class ComplianceRulesTests(unittest.TestCase):
    def test_can_execute_order_blocks_when_market_is_closed(self):
        account = SimpleNamespace(
            equity="50000.00",
            cash="50000.00",
            daytrade_count=0,
            pattern_day_trader=False,
            trading_blocked=False,
            account_blocked=False,
            trade_suspended_by_user=False,
        )

        self.assertFalse(
            engine.can_execute_order(
                account_info=account,
                market_clock=SimpleNamespace(is_open=False),
            )
        )

    def test_can_execute_order_blocks_pdt_risk_accounts(self):
        account = SimpleNamespace(
            equity="12000.00",
            cash="12000.00",
            daytrade_count=3,
            pattern_day_trader=True,
            trading_blocked=False,
            account_blocked=False,
            trade_suspended_by_user=False,
        )

        original = engine.config.ENFORCE_PDT_RULE
        engine.config.ENFORCE_PDT_RULE = True
        try:
            self.assertFalse(engine.can_execute_order(account_info=account))
        finally:
            engine.config.ENFORCE_PDT_RULE = original

    def test_can_execute_order_allows_pdt_accounts_when_rule_disabled(self):
        account = SimpleNamespace(
            equity="12000.00",
            cash="12000.00",
            daytrade_count=3,
            pattern_day_trader=True,
            trading_blocked=False,
            account_blocked=False,
            trade_suspended_by_user=False,
        )

        original = engine.config.ENFORCE_PDT_RULE
        engine.config.ENFORCE_PDT_RULE = False
        try:
            self.assertTrue(engine.can_execute_order(account_info=account, market_clock=SimpleNamespace(is_open=True)))
        finally:
            engine.config.ENFORCE_PDT_RULE = original

    def test_can_open_new_position_respects_limit(self):
        original_limit = engine.config.MAX_OPEN_POSITIONS
        engine.config.MAX_OPEN_POSITIONS = 2
        try:
            self.assertTrue(engine.can_open_new_position(1))
            self.assertFalse(engine.can_open_new_position(2))
        finally:
            engine.config.MAX_OPEN_POSITIONS = original_limit

    def test_calculate_order_plan_uses_validation_exit_levels(self):
        account = SimpleNamespace(
            equity="50000.00",
            cash="50000.00",
            buying_power="50000.00",
            daytrade_count=0,
            pattern_day_trader=False,
            trading_blocked=False,
            account_blocked=False,
            trade_suspended_by_user=False,
        )

        plan = engine.calculate_order_plan(
            symbol="AAPL",
            current_price=100.0,
            atr=2.0,
            account_info=account,
            market_clock=SimpleNamespace(is_open=True),
        )

        self.assertIsNotNone(plan)
        self.assertAlmostEqual(plan["stop_loss"], round(100.0 * (1.0 - engine.config.EXIT_INITIAL_STOP_PCT), 2))
        self.assertAlmostEqual(plan["take_profit"], round(100.0 * (1.0 + engine.config.EXIT_TAKE_PROFIT_PCT), 2))


if __name__ == "__main__":
    unittest.main()
