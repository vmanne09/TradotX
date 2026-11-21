"""Alpaca adapters for the firm. alpaca-py is imported lazily so the rest of the firm
(agents, backtester, tests) works without it installed."""
from __future__ import annotations

import time
from typing import Dict, List

import pandas as pd

from firm.models import AccountSnapshot, OrderTicket, Position
from firm.settings import FirmSettings

TZ = "America/New_York"


def _to_ny_frame(df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    out: Dict[str, pd.DataFrame] = {}
    if df is None or df.empty:
        return out
    if isinstance(df.index, pd.MultiIndex):
        for sym, g in df.groupby(level="symbol"):
            g = g.droplevel("symbol")
            g.index = pd.DatetimeIndex(g.index).tz_convert(TZ)
            out[str(sym).upper()] = g[["open", "high", "low", "close", "volume"]].sort_index()
    return out


class AlpacaBroker:
    def __init__(self, api_key: str, secret_key: str, settings: FirmSettings):
        from alpaca.trading.client import TradingClient

        self.s = settings
        self.client = TradingClient(api_key, secret_key, paper=settings.paper)
        self._known: Dict[str, tuple] | None = None
        self._clock = None
        self._clock_at = 0.0

    def _get_clock(self):
        if self._clock is None or time.time() - self._clock_at > 60:
            self._clock = self.client.get_clock()
            self._clock_at = time.time()
        return self._clock

    def get_account(self) -> AccountSnapshot:
        a = self.client.get_account()
        return AccountSnapshot(
            equity=float(a.equity), cash=float(a.cash), buying_power=float(a.buying_power),
            trading_blocked=bool(getattr(a, "trading_blocked", False)),
            account_blocked=bool(getattr(a, "account_blocked", False)),
        )

    def is_market_open(self, now) -> bool:
        return bool(self._get_clock().is_open)

    def session_close(self, now) -> pd.Timestamp:
        return pd.Timestamp(self._get_clock().next_close).tz_convert(TZ)

    def get_positions(self) -> Dict[str, Position]:
        out = {}
        for p in self.client.get_all_positions():
            qty = float(p.qty)
            if qty != 0:
                out[p.symbol.upper()] = Position(p.symbol.upper(), qty, float(p.avg_entry_price),
                                                 float(p.current_price or 0))
        return out

    def open_order_symbols(self):
        from alpaca.trading.enums import QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        orders = self.client.get_orders(filter=GetOrdersRequest(status=QueryOrderStatus.OPEN)) or []
        return {o.symbol.upper() for o in orders}

    def submit_bracket(self, ticket: OrderTicket) -> str:
        from alpaca.trading.enums import OrderClass, OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest, StopLossRequest, TakeProfitRequest

        today = pd.Timestamp.now(tz=TZ).strftime("%Y%m%d")
        req = MarketOrderRequest(
            symbol=ticket.symbol, qty=int(ticket.qty), side=OrderSide.BUY,
            # DAY is correct here: every position is flattened before the close anyway.
            time_in_force=TimeInForce.DAY, order_class=OrderClass.BRACKET,
            take_profit=TakeProfitRequest(limit_price=round(ticket.target, 2)),
            stop_loss=StopLossRequest(stop_price=round(ticket.stop, 2)),
            # Idempotency: Alpaca rejects a duplicate client_order_id, so a retry can't double-buy.
            client_order_id=f"tdx-{ticket.symbol}-{ticket.strategy}-{today}"[:48],
        )
        order = self.client.submit_order(req)
        self._remember_positions()
        return str(order.id)

    def close_all(self) -> int:
        resp = self.client.close_all_positions(cancel_orders=True) or []
        return len(resp)

    def _remember_positions(self):
        self._known = {s: (p.qty, p.avg_entry) for s, p in self.get_positions().items()}

    def pop_closed_trades(self) -> List[dict]:
        """Detect positions that disappeared since last check and look up their exit fill."""
        from alpaca.trading.enums import OrderSide, QueryOrderStatus
        from alpaca.trading.requests import GetOrdersRequest

        current = {s: (p.qty, p.avg_entry) for s, p in self.get_positions().items()}
        if self._known is None:
            self._known = current
            return []
        closed = []
        for sym, (qty, entry) in self._known.items():
            if sym in current:
                continue
            orders = self.client.get_orders(filter=GetOrdersRequest(
                status=QueryOrderStatus.CLOSED, symbols=[sym], side=OrderSide.SELL, limit=10)) or []
            fill = next((o for o in orders if getattr(o, "filled_avg_price", None)), None)
            if fill is None:
                continue
            exit_px = float(fill.filled_avg_price)
            otype = str(getattr(fill, "order_type", getattr(fill, "type", ""))).lower()
            reason = "stop" if "stop" in otype else "target" if "limit" in otype else "flatten"
            closed.append({"symbol": sym, "qty": qty, "entry": entry, "exit": exit_px,
                           "pnl": (exit_px - entry) * qty, "reason": reason,
                           "time": pd.Timestamp(fill.filled_at).tz_convert(TZ) if fill.filled_at else pd.Timestamp.now(tz=TZ)})
        self._known = current
        return closed


class AlpacaData:
    def __init__(self, api_key: str, secret_key: str, settings: FirmSettings):
        from alpaca.data.historical import StockHistoricalDataClient

        self.s = settings
        self.key, self.secret = api_key, secret_key
        self.client = StockHistoricalDataClient(api_key, secret_key)

    def _bars(self, symbols, timeframe, start, end, feed: str):
        from alpaca.data.enums import Adjustment, DataFeed
        from alpaca.data.requests import StockBarsRequest

        req = StockBarsRequest(symbol_or_symbols=list(symbols), timeframe=timeframe, start=start, end=end,
                               feed=DataFeed(feed.lower()), adjustment=Adjustment.SPLIT)
        return _to_ny_frame(self.client.get_stock_bars(req).df)

    def candidates(self, date: str) -> List[str]:
        syms: List[str] = []
        try:
            from alpaca.data.historical.screener import ScreenerClient
            from alpaca.data.requests import MarketMoversRequest, MostActivesRequest

            sc = ScreenerClient(self.key, self.secret)
            syms += [x.symbol for x in sc.get_most_actives(MostActivesRequest(top=50)).most_actives]
            syms += [x.symbol for x in sc.get_market_movers(MarketMoversRequest(top=20)).gainers]
        except Exception as exc:
            print(f"[research] screener unavailable ({exc}); using fallback universe")
        syms += list(self.s.fallback_universe)
        clean = [s.upper() for s in syms if s and s.isalpha() and len(s) <= 5]
        return list(dict.fromkeys(clean))

    def daily_bars(self, symbols, date, lookback_days):
        from alpaca.data.timeframe import TimeFrame

        end = pd.Timestamp(date, tz=TZ)
        start = end - pd.Timedelta(days=int(lookback_days * 1.6) + 5)
        # Daily history uses consolidated (SIP) volume when the plan allows it; free plans
        # can read SIP history older than 15 minutes. Falls back to the configured feed.
        for feed in ("sip", self.s.data_feed):
            try:
                frames = self._bars(symbols, TimeFrame.Day, start.to_pydatetime(), end.to_pydatetime(), feed)
                return {s: df[df.index < end].tail(lookback_days) for s, df in frames.items()}
            except Exception as exc:
                print(f"[research] daily bars via {feed} failed: {exc}")
        return {}

    def intraday_bars(self, symbols, date, now):
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        now = pd.Timestamp(now)
        start = pd.Timestamp(f"{date} 09:30", tz=TZ)
        frames = self._bars(symbols, TimeFrame(self.s.bar_minutes, TimeFrameUnit.Minute),
                            start.to_pydatetime(), now.to_pydatetime(), self.s.data_feed)
        bar = pd.Timedelta(minutes=self.s.bar_minutes)
        close_t = pd.Timestamp(f"{date} 16:00", tz=TZ)
        return {s: df[(df.index >= start) & (df.index < close_t) & (df.index + bar <= now)]
                for s, df in frames.items()}
