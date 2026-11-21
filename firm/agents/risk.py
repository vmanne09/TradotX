"""Risk Manager: daily circuit breakers and position sizing by dollar risk."""
from __future__ import annotations

import math
from typing import Tuple

from firm.models import AccountSnapshot, DayState, OrderTicket, Review, Signal
from firm.settings import FirmSettings


class RiskManager:
    name = "risk"

    def __init__(self, settings: FirmSettings):
        self.s = settings

    # ---- Day-level gate --------------------------------------------------------
    def day_gate(self, day: DayState, equity: float) -> Tuple[bool, str]:
        """Return (may_open_new_trades, reason). Updates day.halted when a breaker trips."""
        if day.halted:
            return False, day.halt_reason
        day_pnl = equity - day.start_equity
        goal = day.start_equity * self.s.daily_goal_pct
        max_loss = day.start_equity * self.s.max_daily_loss_pct

        if day_pnl >= goal:
            return self._halt(day, f"daily goal reached (+${day_pnl:,.2f} >= ${goal:,.2f}); day locked")
        if day_pnl <= -max_loss:
            return self._halt(day, f"daily loss limit hit (${day_pnl:,.2f} <= -${max_loss:,.2f})")
        if day.consecutive_losses >= self.s.max_consecutive_losses:
            return self._halt(day, f"{day.consecutive_losses} consecutive losses")
        if day.trades_opened >= self.s.max_trades_per_day:
            return False, f"max trades per day ({self.s.max_trades_per_day}) used"
        return True, "ok"

    @staticmethod
    def _halt(day: DayState, reason: str) -> Tuple[bool, str]:
        day.halted = True
        day.halt_reason = reason
        return False, reason

    # ---- Trade-level sizing ----------------------------------------------------
    def size(self, signal: Signal, account: AccountSnapshot, day: DayState, open_positions: int) -> Review:
        if open_positions >= self.s.max_open_positions:
            return Review(False, self.name, f"max open positions ({self.s.max_open_positions})")
        rps = signal.risk_per_share
        if rps <= 0:
            return Review(False, self.name, "invalid stop")

        equity = account.equity
        # Never risk more than what is left before the daily loss limit.
        remaining_loss_budget = day.start_equity * self.s.max_daily_loss_pct + min(0.0, equity - day.start_equity)
        risk_dollars = min(equity * self.s.risk_per_trade_pct, max(0.0, remaining_loss_budget))
        if risk_dollars <= 0:
            return Review(False, self.name, "no loss budget left today")

        shares_by_risk = math.floor(risk_dollars / rps)
        shares_by_cap = math.floor(equity * self.s.max_position_pct / signal.entry)
        spendable = account.buying_power
        if self.s.cash_account_mode:
            spendable = min(spendable, account.cash, day.start_equity - day.buy_notional_used)
        shares_by_cash = math.floor(max(0.0, spendable) / signal.entry)
        qty = min(shares_by_risk, shares_by_cap, shares_by_cash)
        if qty < 1:
            return Review(False, self.name,
                          f"size < 1 share (risk {shares_by_risk}, cap {shares_by_cap}, cash {shares_by_cash})")

        target = signal.entry + self.s.reward_risk * rps
        ticket = OrderTicket(
            symbol=signal.symbol, qty=int(qty), entry=round(signal.entry, 2),
            stop=round(signal.stop, 2), target=round(target, 2), strategy=signal.strategy,
            risk_dollars=round(qty * rps, 2),
        )
        return Review(True, self.name, f"{qty} sh, risk ${ticket.risk_dollars:.2f}", ticket)
