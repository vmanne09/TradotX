"""Simulated broker and in-memory data provider used for backtests and tests.

Fill model (deliberately conservative):
  * Orders sent after bar T closes fill at the OPEN of bar T+1, plus slippage.
  * Stops and targets are checked against each bar's high/low. If both are touched in
    the same bar we assume the STOP hit first.
  * A stop that gaps through fills at the bar open (worse than the stop).
  * Flatten closes at the last completed bar's close, minus slippage.
"""
from __future__ import annotations

from typing import Dict, List

import pandas as pd

from firm.models import AccountSnapshot, OrderTicket, Position
from firm.settings import FirmSettings

TZ = "America/New_York"


class FrameDataProvider:
    """Serves bars from preloaded DataFrames. intraday: {symbol: 5-min bars over many days}."""

    def __init__(self, intraday: Dict[str, pd.DataFrame], daily: Dict[str, pd.DataFrame] | None = None,
                 bar_minutes: int = 5):
        self.bar = pd.Timedelta(minutes=bar_minutes)
        self.intraday = {s.upper(): self._tz(df) for s, df in intraday.items()}
        self.daily = {s.upper(): df for s, df in (daily or {}).items()}
        if not self.daily:
            self.daily = {s: self._to_daily(df) for s, df in self.intraday.items()}
        self._by_day = {
            s: {d: g for d, g in df.groupby(df.index.date)} for s, df in self.intraday.items()
        }

    @staticmethod
    def _tz(df: pd.DataFrame) -> pd.DataFrame:
        df = df.sort_index()
        idx = pd.DatetimeIndex(df.index)
        df.index = idx.tz_localize(TZ) if idx.tz is None else idx.tz_convert(TZ)
        return df

    @staticmethod
    def _to_daily(df: pd.DataFrame) -> pd.DataFrame:
        g = df.groupby(df.index.date)
        out = pd.DataFrame({
            "open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
            "close": g["close"].last(), "volume": g["volume"].sum(),
        })
        out.index = pd.to_datetime(out.index)
        return out

    def sessions(self) -> List[str]:
        days = set()
        for per_day in self._by_day.values():
            days.update(per_day.keys())
        return [d.isoformat() for d in sorted(days)]

    def session_bars(self, symbol: str, date: str) -> pd.DataFrame:
        return self._by_day.get(symbol.upper(), {}).get(pd.Timestamp(date).date(), pd.DataFrame())

    def candidates(self, date: str) -> List[str]:
        return list(self.intraday.keys())

    def daily_bars(self, symbols, date, lookback_days):
        cutoff = pd.Timestamp(date)
        out = {}
        for s in symbols:
            df = self.daily.get(s.upper())
            if df is None:
                continue
            idx = pd.DatetimeIndex(df.index)
            if idx.tz is not None:
                idx = idx.tz_convert(TZ).tz_localize(None)
            out[s.upper()] = df[idx.normalize() < cutoff].tail(lookback_days)
        return out

    def intraday_bars(self, symbols, date, now):
        now = pd.Timestamp(now)
        out = {}
        for s in symbols:
            df = self.session_bars(s, date)
            if df.empty:
                continue
            out[s.upper()] = df[df.index + self.bar <= now]
        return out


class SimBroker:
    def __init__(self, settings: FirmSettings, data: FrameDataProvider, cash: float):
        self.s = settings
        self.data = data
        self.cash = float(cash)
        self.positions: Dict[str, dict] = {}
        self.pending: List[OrderTicket] = []
        self.closed: List[dict] = []
        self.all_closed: List[dict] = []
        self.last_price: Dict[str, float] = {}
        self.now: pd.Timestamp | None = None
        self.date: str | None = None

    # ---- driven by the backtest loop -------------------------------------------------
    def on_bar(self, ts: pd.Timestamp, date: str) -> None:
        """Process bar starting at ts: fill pending entries at its open, then check exits."""
        self.date = date
        slip = self.s.slippage_pct
        for t in list(self.pending):
            bar = self._bar(t.symbol, ts)
            if bar is None:
                continue
            self.pending.remove(t)
            fill = float(bar["open"]) * (1 + slip)
            # keep the planned R distance relative to the actual fill
            risk = t.entry - t.stop
            stop, target = fill - risk, fill + self.s.reward_risk * risk
            cost = fill * t.qty + self.s.commission_per_share * t.qty
            if cost > self.cash + 1e-9:
                continue
            self.cash -= cost
            self.positions[t.symbol] = {"qty": t.qty, "entry": fill, "stop": stop, "target": target}

        for sym, p in list(self.positions.items()):
            bar = self._bar(sym, ts)
            if bar is None:
                continue
            o, h, l, c = (float(bar[k]) for k in ("open", "high", "low", "close"))
            self.last_price[sym] = c
            if l <= p["stop"]:
                self._exit(sym, min(o, p["stop"]) * (1 - slip), ts + self.data.bar, "stop")
            elif h >= p["target"]:
                self._exit(sym, max(o, p["target"]), ts + self.data.bar, "target")

        for sym in list(self.data.intraday):
            bar = self._bar(sym, ts)
            if bar is not None:
                self.last_price[sym] = float(bar["close"])

    def _bar(self, sym, ts):
        df = self.data.session_bars(sym, self.date)
        if df.empty or ts not in df.index:
            return None
        return df.loc[ts]

    def _exit(self, sym, price, when, reason):
        p = self.positions.pop(sym)
        self.cash += price * p["qty"] - self.s.commission_per_share * p["qty"]
        rec = {"symbol": sym, "qty": p["qty"], "entry": p["entry"], "exit": price,
               "pnl": (price - p["entry"]) * p["qty"] - 2 * self.s.commission_per_share * p["qty"],
               "reason": reason, "time": when, "date": self.date}
        self.closed.append(rec)
        self.all_closed.append(rec)

    # ---- broker interface --------------------------------------------------------------
    def get_account(self) -> AccountSnapshot:
        equity = self.cash + sum(p["qty"] * self.last_price.get(s, p["entry"]) for s, p in self.positions.items())
        return AccountSnapshot(equity=equity, cash=self.cash, buying_power=self.cash)

    def is_market_open(self, now) -> bool:
        now = pd.Timestamp(now)
        return pd.Timestamp("09:30").time() <= now.time() <= pd.Timestamp("16:00").time()

    def session_close(self, now) -> pd.Timestamp:
        now = pd.Timestamp(now)
        return now.normalize() + pd.Timedelta(hours=16)

    def get_positions(self) -> Dict[str, Position]:
        return {s: Position(s, p["qty"], p["entry"], self.last_price.get(s, p["entry"]))
                for s, p in self.positions.items()}

    def open_order_symbols(self):
        return {t.symbol for t in self.pending}

    def submit_bracket(self, ticket: OrderTicket) -> str:
        self.pending.append(ticket)
        return f"sim-{ticket.symbol}-{len(self.all_closed) + len(self.pending)}"

    def close_all(self) -> int:
        self.pending.clear()
        n = 0
        for sym in list(self.positions):
            px = self.last_price.get(sym, self.positions[sym]["entry"])
            self._exit(sym, px * (1 - self.s.slippage_pct), self.now, "eod_flatten")
            n += 1
        return n

    def pop_closed_trades(self):
        out, self.closed = self.closed, []
        return out
