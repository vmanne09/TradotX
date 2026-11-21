"""Shared data objects passed between the firm's agents."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pandas as pd


@dataclass
class AccountSnapshot:
    equity: float
    cash: float
    buying_power: float
    trading_blocked: bool = False
    account_blocked: bool = False


@dataclass
class Position:
    symbol: str
    qty: float
    avg_entry: float
    current_price: float = 0.0


@dataclass
class Signal:
    """A trade idea from a strategist. Long-only by default."""
    symbol: str
    strategy: str
    entry: float
    stop: float
    score: float
    bar_time: pd.Timestamp
    reason: str = ""
    side: str = "buy"

    @property
    def risk_per_share(self) -> float:
        return abs(self.entry - self.stop)


@dataclass
class OrderTicket:
    """A fully approved, sized order ready for the execution desk."""
    symbol: str
    qty: int
    entry: float
    stop: float
    target: float
    strategy: str
    risk_dollars: float
    side: str = "buy"
    client_tag: str = ""


@dataclass
class Review:
    approved: bool
    agent: str
    reason: str
    ticket: Optional[OrderTicket] = None


@dataclass
class DayState:
    """Firm's view of the trading day; persisted by the ledger so restarts are safe."""
    date: str
    start_equity: float
    realized_pnl: float = 0.0
    trades_opened: int = 0
    consecutive_losses: int = 0
    buy_notional_used: float = 0.0
    halted: bool = False
    halt_reason: str = ""
    cooldowns: dict = field(default_factory=dict)   # symbol -> ISO timestamp until
    traded_setups: list = field(default_factory=list)  # "SYMBOL:strategy" already taken today
