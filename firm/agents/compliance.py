"""Compliance Officer: rules that must hold no matter how good the trade looks."""
from __future__ import annotations

import pandas as pd

from firm.models import AccountSnapshot, DayState, Review, Signal
from firm.settings import FirmSettings


class ComplianceOfficer:
    name = "compliance"

    def __init__(self, settings: FirmSettings):
        self.s = settings

    def review(self, signal: Signal, account: AccountSnapshot, day: DayState,
               now: pd.Timestamp, market_open: bool) -> Review:
        sym = signal.symbol.upper()
        if not market_open:
            return Review(False, self.name, "market closed")
        if account.trading_blocked or account.account_blocked:
            return Review(False, self.name, "account blocked by broker")
        if sym in {b.upper() for b in self.s.blacklist}:
            return Review(False, self.name, f"{sym} is on the restricted list")
        if signal.side != "buy" and not self.s.allow_short:
            return Review(False, self.name, "short selling disabled")
        t = now.time()
        if t < self.s.no_entry_before:
            return Review(False, self.name, "before entry window")
        if t >= self.s.no_entry_after:
            return Review(False, self.name, "after entry window")
        until = day.cooldowns.get(sym)
        if until and now < pd.Timestamp(until):
            return Review(False, self.name, f"{sym} in cooldown until {until}")
        if f"{sym}:{signal.strategy}" in day.traded_setups:
            return Review(False, self.name, f"{signal.strategy} already traded on {sym} today")
        if self.s.cash_account_mode and day.buy_notional_used >= day.start_equity:
            return Review(False, self.name, "settled cash for today fully used (cash account, T+1)")
        return Review(True, self.name, "ok")
