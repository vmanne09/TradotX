"""Intraday backtester that runs the REAL TradingFirm against SimBroker, bar by bar."""
from __future__ import annotations

from typing import Dict

import pandas as pd

from firm.firm import TradingFirm
from firm.ledger import Ledger
from firm.reporting import scorecard
from firm.settings import FirmSettings
from firm.sim import FrameDataProvider, SimBroker


def run_backtest(data: FrameDataProvider, settings: FirmSettings, verbose: bool = False) -> Dict:
    settings = FirmSettings(**{**settings.__dict__, "live_trading": True, "db_path": ":memory:"})
    broker = SimBroker(settings, data, cash=settings.starting_capital)
    ledger = Ledger(":memory:")
    firm = TradingFirm(settings, broker, data, ledger, verbose=verbose)
    bar = pd.Timedelta(minutes=settings.bar_minutes)

    daily_equity = []
    for date in data.sessions():
        start_equity = broker.get_account().equity
        stamps = sorted({ts for s in data.intraday for ts in data.session_bars(s, date).index})
        for ts in stamps:
            broker.now = ts + bar
            broker.on_bar(ts, date)
            firm.run_cycle(ts + bar)
        # Safety net: nothing is carried overnight even if the flatten window was missed.
        if broker.positions or broker.pending:
            broker.close_all()
            firm._book_closed_trades(ledger.get_or_create_day(date, start_equity), broker.now)
        daily_equity.append({"date": date, "start_equity": start_equity, "end_equity": broker.get_account().equity})

    card = scorecard(broker.all_closed, daily_equity, settings.starting_capital, settings.daily_goal_pct)
    return {"scorecard": card, "trades": broker.all_closed, "daily": daily_equity, "ledger": ledger}
