"""Intraday momentum strategy for market-wide gainers.

Runs alongside the swing strategy with its own position cap and budget. Flow per tick:
  1. every MOMENTUM_SCAN_INTERVAL_SEC: full-market scan -> shortlist -> stream subscriptions
  2. manage pending entry orders (cancel if unfilled after MOMENTUM_ORDER_TIMEOUT_SEC)
  3. manage open momentum positions (breakeven stop, end-of-day flatten)
  4. during the entry window: enter shortlisted names that are above VWAP and near
     the day high, using a marketable limit bracket order priced off a fresh quote.
Every order logs quote age and decision-to-acknowledgement latency.
"""
import json
import sqlite3
import time
from pathlib import Path
from datetime import datetime, time as dtime

import config
import database
from alpaca.trading.enums import OrderClass, OrderSide, OrderType, QueryOrderStatus, TimeInForce
from alpaca.trading.requests import (
    GetOrdersRequest,
    LimitOrderRequest,
    ReplaceOrderRequest,
    StopLossRequest,
    TakeProfitRequest,
)


def _parse_hhmm(value: str) -> dtime:
    hh, mm = value.strip().split(":")
    return dtime(int(hh), int(mm))


def round_price(price: float) -> float:
    return round(price, 2) if price >= 1.0 else round(price, 4)


def in_window(now_et: datetime, start: str, end: str) -> bool:
    return _parse_hhmm(start) <= now_et.time() < _parse_hhmm(end)


def is_entry_setup(price: float, vwap: float, day_high: float, prev_close: float) -> bool:
    """Momentum confirmation: holding the gap, above VWAP and pressing the day high."""
    if price <= 0 or prev_close <= 0:
        return False
    if price / prev_close - 1.0 < config.MOMENTUM_MIN_GAP_PCT:
        return False
    if config.MOMENTUM_REQUIRE_ABOVE_VWAP and price < vwap:
        return False
    if day_high > 0 and price < day_high * (1.0 - config.MOMENTUM_MAX_PULLBACK_FROM_HIGH_PCT):
        return False
    return True


def plan_order(ask: float, equity: float, buying_power: float, budget_fraction: float | None = None):
    """Size and price a marketable-limit bracket. Returns None if it can't be sized."""
    if ask <= 0:
        return None
    limit_price = round_price(ask * (1.0 + config.MOMENTUM_LIMIT_BUFFER_PCT))
    fraction = config.MOMENTUM_BUDGET_FRACTION if budget_fraction is None else budget_fraction
    budget = min(equity * fraction, buying_power * 0.95)
    qty = int(budget // limit_price)
    if qty < 1:
        return None
    return {
        "qty": qty,
        "limit_price": limit_price,
        "stop_price": round_price(limit_price * (1.0 - config.MOMENTUM_STOP_PCT)),
        "take_profit": round_price(limit_price * (1.0 + config.MOMENTUM_TAKE_PROFIT_PCT)),
    }


class EVFilter:
    """Looks up a setup's historical expected value from models/momentum_ev.json (built by
    `python -m research.run momentum`). Reloads when the file changes. No model -> filter off."""

    PATH = Path(__file__).resolve().parent / "models" / "momentum_ev.json"

    def __init__(self):
        self.model = None
        self._mtime = None

    def _load(self):
        try:
            mtime = self.PATH.stat().st_mtime
        except OSError:
            self.model = None
            return
        if mtime != self._mtime:
            self.model = json.loads(self.PATH.read_text())
            self._mtime = mtime

    def check(self, gap: float, minutes: float):
        """(allowed, ev, sample_size). ev is None when the filter is off."""
        if not config.MOMENTUM_EV_FILTER:
            return True, None, 0
        self._load()
        if not self.model:
            return True, None, 0
        from research.stats import model_ev
        ev, n = model_ev(self.model, {"gap": gap, "minutes": minutes})
        return ev >= config.MOMENTUM_MIN_EV_PCT, ev, n

    def any_allowed(self) -> bool:
        """False when no setup in the EV model clears the bar, i.e. every entry would be blocked."""
        if not config.MOMENTUM_EV_FILTER:
            return True
        self._load()
        if not self.model:
            return True
        evs = [b["ev"] for b in self.model.get("buckets", {}).values()] + [self.model.get("overall_ev", 0)]
        return max(evs) >= config.MOMENTUM_MIN_EV_PCT


def ensure_tables():
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS momentum_positions (
                symbol TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                entry_order_id TEXT,
                decision_price REAL,
                limit_price REAL,
                fill_price REAL,
                qty REAL,
                status TEXT NOT NULL,
                submitted_at REAL,
                ack_ms REAL,
                quote_age_ms REAL,
                breakeven_set INTEGER DEFAULT 0,
                PRIMARY KEY (symbol, trade_date)
            )
        """)


class MomentumStrategy:
    def __init__(self, trading_client, scanner, stream, log, watchlist):
        self.client = trading_client
        self.scanner = scanner
        self.stream = stream
        self.log = log
        self.watchlist = set(watchlist)
        self.shortlist = []
        self._last_scan = 0.0
        self.ev_filter = EVFilter()
        self._ev_skipped = set()
        self._paused_logged = None
        self._probe_ok = False      # a probe trade is available today (EV-blocked setups may go through)
        self._probe_logged = None
        ensure_tables()

    # ---------- state ----------
    def _rows(self, where: str, params=()):
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(f"SELECT * FROM momentum_positions WHERE {where}", params)]

    def _update(self, symbol, trade_date, **fields):
        sets = ", ".join(f"{k}=?" for k in fields)
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.execute(f"UPDATE momentum_positions SET {sets} WHERE symbol=? AND trade_date=?",
                         (*fields.values(), symbol, trade_date))

    def can_trade(self) -> bool:
        return config.MOMENTUM_ENABLED and (self.ev_filter.any_allowed() or self._probe_ok)

    def _refresh_probe(self, account, now_et):
        """Whether today's momentum probe is still available (only checked inside the entry window)."""
        self._probe_ok = False
        if not config.PROBES_ENABLED or not in_window(now_et, "09:30", config.MOMENTUM_ENTRY_END):
            return
        try:
            import probes
            ok, _ = probes.status(self.client, float(account.equity))["allow"]["momentum"]
            self._probe_ok = ok
        except Exception as exc:
            self.log(f"Probe check failed (no momentum probe this tick): {exc}")

    # ---------- main tick ----------
    def tick(self, account, clock, can_open_entries: bool):
        if not config.MOMENTUM_ENABLED:
            return
        now_et = clock.timestamp
        today = now_et.date().isoformat()

        self._manage_pending(today)
        self._manage_open(clock, today)

        if not clock.is_open:
            return

        # The full-market sweep costs ~7 API calls a scan plus a live stream. Skip it entirely while the
        # EV model blocks every setup (it reloads automatically when the model file changes), unless
        # today's probe trade is still available.
        self._refresh_probe(account, now_et)
        if not self.ev_filter.any_allowed() and self._probe_ok and self._probe_logged != today:
            self._probe_logged = today
            self.log("Momentum: EV model blocks every setup; scanning for today's single probe trade.")
        if not self.ev_filter.any_allowed() and not self._probe_ok:
            if self._paused_logged != today:
                self._paused_logged = today
                self.log("Momentum scanning paused: no setup in the EV model has a positive edge "
                         "(rerun `python -m research.run momentum` to update it).")
                self.stream.set_symbols([])
            return

        if time.time() - self._last_scan >= config.MOMENTUM_SCAN_INTERVAL_SEC and in_window(
                now_et, "09:30", config.MOMENTUM_ENTRY_END):
            self._scan(float(account.equity))

        if not can_open_entries or not in_window(now_et, config.MOMENTUM_ENTRY_START, config.MOMENTUM_ENTRY_END):
            return
        self._try_entries(account, today, now_et)

    def _scan(self, equity: float):
        self._last_scan = time.time()
        import uptrend
        import reversal
        skip = self.watchlist | uptrend.owned_symbols() | reversal.owned_symbols()  # other strategies' names
        found = [c for c in self.scanner.scan(equity) if c.symbol not in skip]
        self.shortlist = found[: config.MOMENTUM_STREAM_SYMBOLS]
        self.stream.set_symbols([c.symbol for c in self.shortlist])
        s = self.scanner.last_stats
        top = ", ".join(f"{c.symbol} +{c.gap_pct * 100:.1f}%" for c in self.shortlist[:5]) or "none"
        self.log(f"Market scan: {s.get('snapshots')}/{s.get('universe')} stocks in {s.get('ms')}ms, "
                 f"{s.get('passed')} passed filters. Top: {top}")

    # ---------- entries ----------
    def _try_entries(self, account, today, now_et):
        rows_today = self._rows("trade_date=?", (today,))
        traded = {r["symbol"] for r in rows_today}
        active = [r for r in rows_today if r["status"] in ("pending", "open")]
        if len(rows_today) >= config.MOMENTUM_MAX_TRADES_PER_DAY or len(active) >= config.MOMENTUM_MAX_POSITIONS:
            return

        equity = float(account.equity)
        buying_power = float(getattr(account, "buying_power", account.cash) or 0)

        for c in self.shortlist:
            if c.symbol in traded:
                continue
            live = self.stream.get(c.symbol, config.MOMENTUM_MAX_QUOTE_AGE_SEC)
            if live is None:
                continue  # never trade on a stale price
            price = live.get("last") or (live["bid"] + live["ask"]) / 2
            day_high = max(c.day_high, price)
            if not is_entry_setup(price, c.vwap, day_high, c.prev_close):
                continue
            spread = (live["ask"] - live["bid"]) / ((live["ask"] + live["bid"]) / 2) if live["bid"] > 0 else 1
            if spread > config.MOMENTUM_MAX_SPREAD_PCT:
                continue

            gap = price / c.prev_close - 1
            minutes = (now_et.hour * 60 + now_et.minute) - 570
            allowed, ev, n = self.ev_filter.check(gap, minutes)
            if not allowed and self._probe_ok:
                import probes
                plan = plan_order(live["ask"], equity, buying_power,
                                  budget_fraction=probes.budget(equity) / equity if equity else 0)
                if plan and self._submit_entry(c.symbol, today, price, live, plan):
                    probes.record("momentum", c.symbol, self._last_order_id, plan["limit_price"], plan["qty"],
                                  "EV filter", expected_ret=ev, today=today)
                    self._probe_ok = False
                    self.log(f"🔬 PROBE (momentum, blocked by EV filter {ev * 100:+.2f}%, n={n}): {c.symbol} "
                             f"{plan['qty']} shs limit ${plan['limit_price']:,.2f}")
                    return
                continue
            if not allowed:
                if (today, c.symbol) not in self._ev_skipped:
                    self._ev_skipped.add((today, c.symbol))
                    self.log(f"EV filter skipped {c.symbol}: gap +{gap * 100:.1f}% at {minutes:.0f} min after open "
                             f"has historical EV {ev * 100:+.2f}% (n={n}) < {config.MOMENTUM_MIN_EV_PCT * 100:.2f}%")
                continue
            plan = plan_order(live["ask"], equity, buying_power)
            if plan is None:
                continue
            if self._submit_entry(c.symbol, today, price, live, plan):
                return  # one entry per tick; account state refreshes next tick

    def _submit_entry(self, symbol, today, decision_price, live, plan) -> bool:
        req = LimitOrderRequest(
            symbol=symbol,
            qty=plan["qty"],
            side=OrderSide.BUY,
            time_in_force=TimeInForce.DAY,
            limit_price=plan["limit_price"],
            order_class=OrderClass.BRACKET,
            take_profit=TakeProfitRequest(limit_price=plan["take_profit"]),
            stop_loss=StopLossRequest(stop_price=plan["stop_price"]),
        )
        t0 = time.perf_counter()
        try:
            order = self.client.submit_order(req)
        except Exception as exc:
            self.log(f"Momentum entry rejected for {symbol}: {exc}")
            return False
        ack_ms = (time.perf_counter() - t0) * 1000
        self._last_order_id = str(order.id)

        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.execute(
                """INSERT OR REPLACE INTO momentum_positions
                   (symbol, trade_date, entry_order_id, decision_price, limit_price, qty, status,
                    submitted_at, ack_ms, quote_age_ms)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
                (symbol, today, str(order.id), decision_price, plan["limit_price"], plan["qty"],
                 time.time(), ack_ms, live["age_ms"]),
            )
        database.log_trade_execution(str(order.id), symbol, plan["qty"], plan["limit_price"],
                                     plan["take_profit"], plan["stop_price"])
        self.log(f"MOMENTUM ENTRY: {symbol} {plan['qty']} shs limit ${plan['limit_price']:,.2f} "
                 f"(TP ${plan['take_profit']:,.2f} / SL ${plan['stop_price']:,.2f}) | "
                 f"quote age {live['age_ms']:.0f}ms, order ack {ack_ms:.0f}ms")
        return True

    def _manage_pending(self, today):
        for row in self._rows("status='pending'"):
            try:
                order = self.client.get_order_by_id(row["entry_order_id"])
            except Exception as exc:
                self.log(f"Could not check momentum order for {row['symbol']}: {exc}")
                continue
            status = str(getattr(order.status, "value", order.status))
            filled_qty = float(order.filled_qty or 0)

            if status == "filled":
                fill = float(order.filled_avg_price or 0)
                slip = (fill / row["decision_price"] - 1) * 100 if row["decision_price"] else 0
                fill_ms = (order.filled_at.timestamp() - row["submitted_at"]) * 1000 if order.filled_at else 0
                self._update(row["symbol"], row["trade_date"], status="open", fill_price=fill, qty=filled_qty)
                self.log(f"MOMENTUM FILLED: {row['symbol']} {filled_qty:g} @ ${fill:,.2f} "
                         f"(slippage {slip:+.2f}% vs decision, filled {fill_ms:.0f}ms after submit)")
            elif status in ("canceled", "expired", "rejected"):
                new_status = "open" if filled_qty > 0 else "cancelled"
                self._update(row["symbol"], row["trade_date"], status=new_status, qty=filled_qty,
                             fill_price=float(order.filled_avg_price or 0) or None)
            elif time.time() - row["submitted_at"] > config.MOMENTUM_ORDER_TIMEOUT_SEC:
                try:
                    self.client.cancel_order_by_id(row["entry_order_id"])
                    self.log(f"Momentum entry for {row['symbol']} not filled in "
                             f"{config.MOMENTUM_ORDER_TIMEOUT_SEC:g}s; cancelling (price moved away)")
                except Exception as exc:
                    self.log(f"Cancel failed for {row['symbol']}: {exc}")

    # ---------- open positions ----------
    def _open_orders(self, symbol):
        req = GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[symbol], nested=True)
        return self.client.get_orders(filter=req) or []

    def _manage_open(self, clock, today):
        open_rows = self._rows("status='open'")
        if not open_rows:
            return
        try:
            positions = {p.symbol: p for p in self.client.get_all_positions()}
        except Exception as exc:
            self.log(f"Momentum position refresh failed: {exc}")
            return

        flatten = clock.is_open and not in_window(clock.timestamp, "09:30", config.MOMENTUM_FLATTEN_AT)
        for row in open_rows:
            sym = row["symbol"]
            pos = positions.get(sym)
            if pos is None:
                self._update(sym, row["trade_date"], status="closed")  # bracket stop or target hit
                self.log(f"MOMENTUM CLOSED: {sym} exited by bracket order")
                continue

            if flatten or (clock.is_open and row["trade_date"] != today):
                self._flatten(sym, row)
                continue

            entry = float(pos.avg_entry_price)
            price = float(pos.current_price or 0)
            if not row["breakeven_set"] and price >= entry * (1 + config.MOMENTUM_BREAKEVEN_TRIGGER_PCT):
                self._move_stop_to_breakeven(sym, row, entry)

    def _move_stop_to_breakeven(self, sym, row, entry):
        try:
            for parent in self._open_orders(sym):
                for leg in (parent.legs or []):
                    if leg.order_type == OrderType.STOP and leg.side == OrderSide.SELL:
                        self.client.replace_order_by_id(leg.id, ReplaceOrderRequest(stop_price=round_price(entry)))
                        self._update(sym, row["trade_date"], breakeven_set=1)
                        self.log(f"MOMENTUM STOP -> BREAKEVEN: {sym} stop moved to ${entry:,.2f}")
                        return
        except Exception as exc:
            self.log(f"Breakeven stop update failed for {sym}: {exc}")

    def _flatten(self, sym, row):
        try:
            for order in self._open_orders(sym):
                self.client.cancel_order_by_id(order.id)
            # Bracket legs hold the shares until the cancel lands; wait briefly for that.
            for _ in range(20):
                if not self._open_orders(sym):
                    break
                time.sleep(0.1)
            self.client.close_position(sym)
            self._update(sym, row["trade_date"], status="closed")
            self.log(f"MOMENTUM FLATTEN: {sym} closed at end of intraday window")
        except Exception as exc:
            self.log(f"Flatten failed for {sym}: {exc}")
