"""TradingFirm: the orchestrator ("CIO") that runs one decision cycle per completed bar.

Broker interface (see firm.sim.SimBroker and firm.alpaca_adapter.AlpacaBroker):
    get_account() -> AccountSnapshot
    is_market_open(now) -> bool
    session_close(now) -> pd.Timestamp
    get_positions() -> dict[str, Position]
    open_order_symbols() -> set[str]
    submit_bracket(ticket) -> str
    close_all() -> int
    pop_closed_trades() -> list[dict(symbol, qty, entry, exit, pnl, reason, time)]

Data interface (see firm.sim.FrameDataProvider and firm.alpaca_adapter.AlpacaData):
    candidates(date) -> list[str]
    daily_bars(symbols, date, lookback_days) -> dict[str, DataFrame]   (bars strictly before date)
    intraday_bars(symbols, date, now) -> dict[str, DataFrame]          (COMPLETED bars only)
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List

import pandas as pd

from firm import indicators
from firm.agents.compliance import ComplianceOfficer
from firm.agents.execution import ExecutionTrader
from firm.agents.portfolio import PortfolioManager
from firm.agents.research import ResearchAnalyst
from firm.agents.risk import RiskManager
from firm.agents.strategies import build_strategists
from firm.ledger import Ledger
from firm.models import DayState
from firm.settings import FirmSettings

TZ = "America/New_York"


class TradingFirm:
    def __init__(self, settings: FirmSettings, broker, data, ledger: Ledger, verbose: bool = True):
        self.s = settings
        self.broker = broker
        self.data = data
        self.ledger = ledger
        self.verbose = verbose

        self.research = ResearchAnalyst(settings)
        self.strategists = build_strategists(settings)
        self.pm = PortfolioManager(settings)
        self.compliance = ComplianceOfficer(settings)
        self.risk = RiskManager(settings)
        self.execution = ExecutionTrader(settings, broker)

        self._universe_date: str | None = None
        self.universe: List[str] = []
        self._seen_signals: set = set()
        self._last_gate_reason: str | None = None
        self._flattened_date: str | None = None

    # ------------------------------------------------------------------------------
    def _log(self, now, agent, action, symbol=None, detail=""):
        self.ledger.log(now, agent, action, symbol, detail)
        if self.verbose:
            sym = f" {symbol}" if symbol else ""
            print(f"[{pd.Timestamp(now).strftime('%Y-%m-%d %H:%M')}] {agent:<11}{action}{sym} {detail}".rstrip())

    @staticmethod
    def _session_open(date_str: str) -> pd.Timestamp:
        return pd.Timestamp(f"{date_str} 09:30", tz=TZ)

    def _at(self, date_str: str, t) -> pd.Timestamp:
        return pd.Timestamp(datetime.combine(pd.Timestamp(date_str).date(), t)).tz_localize(TZ)

    # ------------------------------------------------------------------------------
    def run_cycle(self, now: pd.Timestamp) -> Dict[str, object]:
        now = pd.Timestamp(now)
        now = now.tz_localize(TZ) if now.tzinfo is None else now.tz_convert(TZ)
        date = now.date().isoformat()
        summary: Dict[str, object] = {"time": now, "orders": 0}

        account = self.broker.get_account()
        day = self.ledger.get_or_create_day(date, account.equity)
        self._book_closed_trades(day, now)

        if not self.broker.is_market_open(now):
            self.ledger.save_day(day)
            summary["status"] = "market closed"
            return summary

        # 1) End-of-day: the firm never holds intraday trades overnight.
        flatten_ts = min(self._at(date, self.s.flatten_at),
                         self.broker.session_close(now) - pd.Timedelta(minutes=10))
        if now >= flatten_ts:
            if self._flattened_date != date:
                closed = self.execution.flatten()
                self._flattened_date = date
                self._log(now, "execution", "FLATTEN", detail=f"closed {closed} position(s) before the bell")
                self._book_closed_trades(day, now)
            self.ledger.save_day(day)
            summary["status"] = "flattened"
            return summary

        # 2) Research: build today's universe once the first bar has printed.
        if self._universe_date != date:
            if not self._build_universe(date, now):
                summary["status"] = "waiting for first bar"
                return summary

        # 3) Risk desk: daily circuit breakers.
        may_trade, gate_reason = self.risk.day_gate(day, account.equity)
        if not may_trade:
            if gate_reason != self._last_gate_reason:
                self._log(now, "risk", "NO NEW ENTRIES", detail=gate_reason)
                self._last_gate_reason = gate_reason
            self.ledger.save_day(day)
            summary["status"] = gate_reason
            return summary
        self._last_gate_reason = None

        if now.time() < self.s.no_entry_before:
            summary["status"] = "opening range forming"
            return summary

        # 4) Strategy desk on completed bars.
        symbols = list(self.universe)
        if self.s.use_market_filter and self.s.market_symbol not in symbols:
            symbols.append(self.s.market_symbol)
        bars = self.data.intraday_bars(symbols, date, now)
        market_ok = self._market_ok(bars)
        session_open = self._session_open(date)

        signals = []
        for sym in self.universe:
            df = bars.get(sym)
            if df is None or df.empty:
                continue
            df = indicators.enrich(df)  # once per symbol, shared by every strategist
            for desk in self.strategists:
                sig = desk.evaluate(sym, df, session_open)
                if sig is None:
                    continue
                key = (sym, desk.name, str(sig.bar_time))
                if key in self._seen_signals:
                    continue
                self._seen_signals.add(key)
                signals.append(sig)
                self._log(now, desk.name, "SIGNAL", sym, f"entry {sig.entry:.2f} stop {sig.stop:.2f} | {sig.reason}")

        # 5) Portfolio manager -> compliance -> risk -> execution.
        positions = self.broker.get_positions()
        busy = set(positions) | set(self.broker.open_order_symbols())
        if signals and not market_ok:
            self._log(now, "portfolio", "STAND ASIDE", detail=f"{self.s.market_symbol} below VWAP")
        picks = self.pm.select(signals, busy, len(positions), market_ok)

        open_count = len(busy)
        for sig in picks:
            comp = self.compliance.review(sig, account, day, now, market_open=True)
            if not comp.approved:
                self._log(now, "compliance", "REJECT", sig.symbol, comp.reason)
                continue
            rev = self.risk.size(sig, account, day, open_count)
            if not rev.approved:
                self._log(now, "risk", "REJECT", sig.symbol, rev.reason)
                continue
            t = rev.ticket
            day.traded_setups.append(f"{t.symbol}:{t.strategy}")
            if not self.s.live_trading:
                self._log(now, "execution", "DRY-RUN", t.symbol,
                          f"would buy {t.qty} @ ~{t.entry:.2f}, stop {t.stop:.2f}, target {t.target:.2f}")
                continue
            try:
                order_id = self.execution.submit(t)
            except Exception as exc:  # broker rejected the order
                self._log(now, "execution", "ORDER FAILED", t.symbol, str(exc))
                continue
            notional = t.qty * t.entry
            day.trades_opened += 1
            day.buy_notional_used += notional
            account.cash -= notional
            account.buying_power -= notional
            open_count += 1
            summary["orders"] = int(summary["orders"]) + 1
            self.ledger.open_trade(date, t, order_id, now)
            self._log(now, "execution", "BUY", t.symbol,
                      f"{t.qty} @ ~{t.entry:.2f} stop {t.stop:.2f} target {t.target:.2f} risk ${t.risk_dollars:.2f} [{t.strategy}]")

        self.ledger.save_day(day)
        summary["status"] = "ok"
        return summary

    # ------------------------------------------------------------------------------
    def _build_universe(self, date: str, now: pd.Timestamp) -> bool:
        candidates = self.data.candidates(date)
        first_bars = self.data.intraday_bars(candidates, date, now)
        if not any(df is not None and not df.empty for df in first_bars.values()):
            return False
        today_open = {s: float(df["open"].iloc[0]) for s, df in first_bars.items() if df is not None and not df.empty}
        daily = self.data.daily_bars(candidates, date, 40)
        ranked = self.research.build_universe(candidates, daily, today_open)
        self.universe = [r["symbol"] for r in ranked]
        self._universe_date = date
        self._seen_signals.clear()
        top = ", ".join(f"{r['symbol']}({r['gap_pct'] * 100:+.1f}%)" for r in ranked[:8])
        self._log(now, "research", "UNIVERSE", detail=f"{len(self.universe)} names: {top}")
        return True

    def _market_ok(self, bars) -> bool:
        if not self.s.use_market_filter:
            return True
        df = bars.get(self.s.market_symbol)
        if df is None or df.empty:
            return True  # no market data: do not block, strategies still need confirmation
        v = indicators.vwap(df).iloc[-1]
        return float(df["close"].iloc[-1]) >= float(v)

    def _book_closed_trades(self, day: DayState, now: pd.Timestamp) -> None:
        for ct in self.broker.pop_closed_trades():
            pnl = float(ct["pnl"])
            day.realized_pnl += pnl
            if pnl < 0:
                day.consecutive_losses += 1
                until = pd.Timestamp(ct.get("time", now)) + pd.Timedelta(minutes=self.s.symbol_cooldown_minutes)
                day.cooldowns[ct["symbol"]] = until.isoformat()
            else:
                day.consecutive_losses = 0
            self.ledger.close_trade(ct["symbol"], float(ct["exit"]), pnl, ct.get("time", now), ct.get("reason", ""))
            self._log(ct.get("time", now), "backoffice", "CLOSED", ct["symbol"],
                      f"{ct['qty']:g} sh {ct['entry']:.2f} -> {ct['exit']:.2f} = ${pnl:+.2f} ({ct.get('reason', '')})")
