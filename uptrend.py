"""Steady Uptrend strategy: holds the top-ranked stocks from models/top_odds.json for about a month.

It follows what research/top_odds.py tested out of sample: buy the highest-ranked names from the latest
daily ranking and hold each one for 21 trading sessions after the ranking date. The research found the
edge at the 1-month horizon only (1 and 2 weeks were not significant), so positions are held for the
full month instead of being traded on short-term wiggles.

Risk controls the ranking test did not include (they limit damage; they are not the edge):
  - a wide protective stop: 2x the stock's typical monthly move, between 8% and 20% below entry
  - no new entries if the ranking is stale or its latest out-of-sample test no longer passes
  - the account-level weekly governor still applies
Fractional (dollar-amount) orders let a $1,000 account hold 5 names. Alpaca doesn't allow stop legs on
fractional orders, so the stop is checked by the bot every cycle rather than resting on Alpaca's servers.
"""
import json
import math
import sqlite3
from datetime import date, datetime, timedelta, time as dtime
from pathlib import Path

import pandas as pd

import config
import database

MODEL_PATH = Path(__file__).resolve().parent / "models" / "top_odds.json"
ET = "America/New_York"
ACTIVE = ("pending", "open", "closing")
STOP_COOLDOWN_DAYS = 30  # don't buy back a name the stop just sold while it's still on the list


def _hhmm(value: str) -> dtime:
    h, m = value.split(":")
    return dtime(int(h), int(m))


# ------------------------------------------------------------------ storage
def ensure_tables():
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS uptrend_positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                status TEXT NOT NULL,          -- pending, open, closing, closed, cancelled
                rank INTEGER,
                p_up REAL,                     -- the ranking's 1-month odds of a gain at entry
                list_as_of TEXT,
                entry_order_id TEXT,
                entry_date TEXT,
                decision_price REAL,
                notional REAL,
                fill_price REAL,
                qty REAL,
                stop_pct REAL,
                stop_price REAL,
                exit_due TEXT,
                exit_order_id TEXT,
                exit_reason TEXT,
                exit_price REAL,
                realized_pl REAL,
                closed_at TEXT
            )
        """)


def rows(where: str = "1=1", params=()) -> list[dict]:
    try:
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(f"SELECT * FROM uptrend_positions WHERE {where}", params)]
    except sqlite3.OperationalError:  # table not created yet (bot never started this strategy)
        return []


def owned_symbols() -> set:
    """Symbols this strategy holds or is buying/selling; the other strategies leave them alone."""
    return {r["symbol"] for r in rows(f"status IN ({','.join('?' * len(ACTIVE))})", ACTIVE)}


def _momentum_symbols() -> set:
    try:
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            return {r[0] for r in conn.execute("SELECT symbol FROM momentum_positions WHERE status IN ('pending','open')")}
    except sqlite3.OperationalError:
        return set()


def _update(row_id: int, **fields):
    sets = ", ".join(f"{k}=?" for k in fields)
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute(f"UPDATE uptrend_positions SET {sets} WHERE id=?", (*fields.values(), row_id))


# ------------------------------------------------------------------ rules (pure, unit-tested)
def load_model(path: Path = MODEL_PATH) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def stop_pct(annual_vol: float) -> float:
    """Stop distance: UPTREND_STOP_SIGMA x the typical 1-month move, clamped to the min/max."""
    lo, hi = config.UPTREND_STOP_MIN_PCT, config.UPTREND_STOP_MAX_PCT
    if not annual_vol or annual_vol != annual_vol or annual_vol <= 0:
        return hi
    return float(min(hi, max(lo, config.UPTREND_STOP_SIGMA * annual_vol * math.sqrt(21 / 252))))


def gate(model: dict | None, today: date) -> tuple[bool, str]:
    """Whether new entries are allowed from this ranking, and why not."""
    if not model or not model.get("top"):
        return False, "no ranking file yet"
    if config.UPTREND_REQUIRE_PROVEN and not (model.get("proven") and model.get("beats_average")):
        return False, "the latest ranking no longer beats the average stock out of sample"
    try:
        as_of = date.fromisoformat(str(model.get("as_of", ""))[:10])
    except ValueError:
        return False, "ranking has no date"
    age = (today - as_of).days
    if age > config.UPTREND_MAX_LIST_AGE_DAYS:
        return False, f"ranking is {age} days old (refresh runs after each close)"
    return True, ""


def candidates(model: dict, exclude: set) -> list[dict]:
    """Ranked picks not already held or blocked, each with its 1-based rank."""
    out = []
    for i, t in enumerate(model.get("top", []), 1):
        if t["symbol"] not in exclude:
            out.append({**t, "rank": i})
    return out


def position_budget(equity: float, buying_power: float) -> float:
    per_slot = equity * config.UPTREND_BUDGET_FRACTION / max(1, config.UPTREND_MAX_POSITIONS)
    return round(max(0.0, min(per_slot, buying_power * 0.95)), 2)


def exit_reason(price: float, stop_price: float, today: date, exit_due: date, now: dtime) -> str | None:
    if stop_price and price <= stop_price:
        return "STOP"
    if today > exit_due or (today == exit_due and now >= _hhmm(config.UPTREND_EXIT_AFTER)):
        return "HOLD_END"
    return None


def nth_session_after(start: date, n: int, sessions: list[date] | None = None) -> date:
    """The n-th trading session after `start`, from the exchange calendar when given (falls back to
    weekdays, which can be off by a holiday)."""
    days = sorted(d for d in (sessions or []) if d > start)
    if len(days) >= n:
        return days[n - 1]
    return pd.bdate_range(start + timedelta(days=1), periods=n)[-1].date()


# ------------------------------------------------------------------ strategy
class UptrendStrategy:
    def __init__(self, trading_client, data_client, log, model_path: Path = MODEL_PATH):
        self.client = trading_client
        self.data = data_client
        self.log = log
        self.model_path = model_path
        self._model, self._mtime = None, None
        self._said = {}  # message key -> day, so pauses are logged once a day
        self._skip_today = set()
        ensure_tables()

    def _once(self, key: str, today: str, msg: str):
        if self._said.get(key) != today:
            self._said[key] = today
            self.log(msg)

    def model(self) -> dict | None:
        try:
            mtime = self.model_path.stat().st_mtime
            if mtime != self._mtime:
                self._model, self._mtime = json.loads(self.model_path.read_text(encoding="utf-8")), mtime
        except (OSError, ValueError):
            self._model = None
        return self._model

    def status(self, today: date) -> tuple[bool, str]:
        return gate(self.model(), today)

    # ---------- main tick (called on the swing cadence) ----------
    def tick(self, account, clock, can_open_entries: bool):
        if not config.UPTREND_ENABLED:
            return
        now_et = pd.Timestamp(clock.timestamp).tz_convert(ET)
        self._manage_orders()
        if not clock.is_open:
            return
        active = rows(f"status IN ({','.join('?' * len(ACTIVE))})", ACTIVE)
        slots = config.UPTREND_MAX_POSITIONS - len(active)
        ok, why = self.status(now_et.date())
        state = "open" if ok and can_open_entries else f"paused ({why or 'account limits or order routing off'})"
        self._once("status", now_et.date().isoformat(),
                   f"Steady Uptrend: {len(active)}/{config.UPTREND_MAX_POSITIONS} slots used; new entries {state}")
        in_entry_window = _hhmm(config.UPTREND_ENTRY_AFTER) <= now_et.time() < _hhmm(config.UPTREND_EXIT_AFTER)
        want_entries = can_open_entries and slots > 0 and in_entry_window
        if not any(r["status"] == "open" for r in active) and not want_entries:
            return
        positions = {p.symbol: p for p in self.client.get_all_positions()}
        self._manage_open(positions, now_et)
        if want_entries:
            self._try_entry(account, positions, now_et, active)

    # ---------- orders ----------
    def _manage_orders(self):
        for row in rows("status IN ('pending','closing')"):
            order_id = row["entry_order_id"] if row["status"] == "pending" else row["exit_order_id"]
            try:
                order = self.client.get_order_by_id(order_id)
            except Exception as exc:
                self.log(f"Could not check Uptrend order for {row['symbol']}: {exc}")
                continue
            status = str(getattr(order.status, "value", order.status))
            filled_qty = float(order.filled_qty or 0)
            fill = float(order.filled_avg_price or 0)
            if row["status"] == "pending":
                if status == "filled" or (status in ("canceled", "expired", "rejected") and filled_qty > 0):
                    stop = round(fill * (1 - row["stop_pct"]), 2)
                    _update(row["id"], status="open", fill_price=fill, qty=filled_qty, stop_price=stop)
                    self.log(f"UPTREND FILLED: {row['symbol']} {filled_qty:g} shs @ ${fill:,.2f} "
                             f"(${fill * filled_qty:,.2f}); stop ${stop:,.2f}, sell on {row['exit_due']}")
                elif status in ("canceled", "expired", "rejected"):
                    _update(row["id"], status="cancelled")
                    self.log(f"Uptrend entry for {row['symbol']} {status}; slot freed")
            elif status == "filled":
                pl = (fill - row["fill_price"]) * row["qty"] if row["fill_price"] else None
                _update(row["id"], status="closed", exit_price=fill, realized_pl=pl,
                        closed_at=datetime.now().isoformat(timespec="seconds"))
                ret = (fill / row["fill_price"] - 1) * 100 if row["fill_price"] else 0
                self.log(f"UPTREND SOLD: {row['symbol']} @ ${fill:,.2f} ({row['exit_reason']}) "
                         f"{ret:+.2f}% / {pl or 0:+,.2f}")
            elif status in ("canceled", "expired", "rejected"):
                _update(row["id"], status="open", exit_order_id=None, exit_reason=None)  # retry next cycle

    def _manage_open(self, positions: dict, now_et: pd.Timestamp):
        today = now_et.date()
        for row in rows("status='open'"):
            pos = positions.get(row["symbol"])
            if pos is None:
                _update(row["id"], status="closed", exit_reason="closed outside the bot",
                        closed_at=datetime.now().isoformat(timespec="seconds"))
                self.log(f"Uptrend: {row['symbol']} is no longer in the account; marked closed")
                continue
            price = float(pos.current_price or 0)
            reason = exit_reason(price, row["stop_price"] or 0, today, date.fromisoformat(row["exit_due"]),
                                 now_et.time())
            if reason:
                self._sell(row, price, reason)

    def _sell(self, row: dict, price: float, reason: str):
        try:
            order = self.client.close_position(row["symbol"])
        except Exception as exc:
            self.log(f"Uptrend sell failed for {row['symbol']} (will retry): {exc}")
            return
        _update(row["id"], status="closing", exit_order_id=str(order.id), exit_reason=reason)
        why = "stop hit" if reason == "STOP" else "1-month hold complete"
        self.log(f"UPTREND SELL: {row['symbol']} near ${price:,.2f} ({why})")

    # ---------- entries ----------
    def _try_entry(self, account, positions: dict, now_et: pd.Timestamp, active: list):
        today = now_et.date()
        model = self.model()
        ok, why = gate(model, today)
        if not ok:
            return  # reason logged once a day by tick()
        cooldown = (today - timedelta(days=STOP_COOLDOWN_DAYS)).isoformat()
        stopped = {r["symbol"] for r in rows("exit_reason='STOP' AND closed_at>=?", (cooldown,))}
        exclude = set(positions) | {r["symbol"] for r in active} | _momentum_symbols() | stopped | self._skip_today
        import reversal
        exclude |= reversal.owned_symbols()
        exclude |= set(config.TARGET_WATCHLIST) & set(positions)
        picks = candidates(model, exclude)
        if not picks:
            return
        budget = position_budget(float(account.equity), float(getattr(account, "buying_power", account.cash) or 0))
        if budget < config.UPTREND_MIN_ORDER_USD:
            self._once("budget", today.isoformat(),
                       f"Steady Uptrend: ${budget:,.2f} per position is below the ${config.UPTREND_MIN_ORDER_USD:g} minimum")
            return
        self._buy(picks[0], budget, model, today)  # one per cycle; account figures refresh next cycle

    def _latest_price(self, symbol: str) -> float:
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockLatestTradeRequest
        feed = DataFeed.SIP if config.DATA_FEED == "sip" else DataFeed.IEX
        trade = self.data.get_stock_latest_trade(StockLatestTradeRequest(symbol_or_symbols=symbol, feed=feed))
        return float(trade[symbol].price)

    def _sessions(self, start: date) -> list[date]:
        try:
            from alpaca.trading.requests import GetCalendarRequest
            cal = self.client.get_calendar(GetCalendarRequest(start=start, end=start + timedelta(days=60)))
            return [c.date for c in cal]
        except Exception:
            return []

    def _buy(self, pick: dict, budget: float, model: dict, today: date):
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest
        sym = pick["symbol"]
        try:
            asset = self.client.get_asset(sym)
            price = self._latest_price(sym)
        except Exception as exc:
            self._skip_today.add(sym)
            self.log(f"Uptrend skipped {sym}: could not price it ({exc})")
            return
        if not getattr(asset, "tradable", False):
            self._skip_today.add(sym)
            self.log(f"Uptrend skipped {sym}: not tradable on Alpaca")
            return
        drift = price / pick["price"] - 1 if pick.get("price") else 0
        if abs(drift) > config.UPTREND_MAX_PRICE_DRIFT_PCT:
            self._skip_today.add(sym)
            self.log(f"Uptrend skipped {sym}: price moved {drift * 100:+.1f}% since the ranking (news? data error?)")
            return
        if getattr(asset, "fractionable", False):
            req = MarketOrderRequest(symbol=sym, notional=budget, side=OrderSide.BUY, time_in_force=TimeInForce.DAY)
            qty_note = f"~{budget / price:.4f} shs"
        else:
            qty = int(budget // price)
            if qty < 1:
                self._skip_today.add(sym)
                self.log(f"Uptrend skipped {sym}: ${price:,.2f} a share is over the ${budget:,.2f} slot "
                         "and it can't be bought in fractions")
                return
            req = MarketOrderRequest(symbol=sym, qty=qty, side=OrderSide.BUY, time_in_force=TimeInForce.DAY)
            qty_note = f"{qty} shs"
        try:
            order = self.client.submit_order(req)
        except Exception as exc:
            self._skip_today.add(sym)
            self.log(f"Uptrend entry rejected for {sym}: {exc}")
            return

        sp = stop_pct(pick.get("vol"))
        as_of = date.fromisoformat(str(model["as_of"])[:10])
        due = nth_session_after(as_of, config.UPTREND_HOLD_SESSIONS, self._sessions(as_of))
        p_up = ((pick.get("odds") or {}).get("1 month") or {}).get("p_up")
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.execute(
                """INSERT INTO uptrend_positions (symbol, status, rank, p_up, list_as_of, entry_order_id, entry_date,
                   decision_price, notional, stop_pct, stop_price, exit_due)
                   VALUES (?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (sym, pick["rank"], p_up, as_of.isoformat(), str(order.id), today.isoformat(), price, budget, sp,
                 round(price * (1 - sp), 2), due.isoformat()))
        odds = f", 1-month odds {p_up * 100:.0f}%" if p_up else ""
        self.log(f"UPTREND BUY: {sym} ${budget:,.2f} ({qty_note} @ ~${price:,.2f}), rank #{pick['rank']}{odds}; "
                 f"stop -{sp * 100:.0f}%, sell on {due.isoformat()}")
