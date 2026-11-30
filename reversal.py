"""Reversal agent: paper test of research idea Q1 (short-term reversal in uptrends).

It trades the rule exactly as research/queue.py tested it, so live results can be compared with the
backtest:
  * each weekday evening the research run saves Q1's ranked picks from that day's close
    (models/reversal_picks.json): the worst 5-day losers among liquid stocks still above their
    200-day average
  * the next trading day, just before the close (REVERSAL_TRADE_AFTER, 15:45 ET), the agent buys the
    top REVERSAL_TOP_N names it can (REVERSAL_BUDGET_FRACTION of equity split evenly, fractional orders)
  * it sells the whole basket at the close REVERSAL_HOLD_SESSIONS trading days later, then buys the
    next basket the same afternoon
  * no stop-loss (the backtest had none); the weekly risk governor still gates new baskets
  * new baskets pause if Q1's latest research verdict turns negative or the pick list is stale
SPY's price is recorded at each buy and sell, so every basket is scored against SPY over the same days.
"""
import json
import sqlite3
from datetime import date, datetime, timedelta, time as dtime
from pathlib import Path

import pandas as pd

import config
import database

ET = "America/New_York"
MODELS = Path(__file__).resolve().parent / "models"
PICKS_PATH = MODELS / "reversal_picks.json"
QUEUE_PATH = MODELS / "research_queue.json"
ACTIVE = ("pending", "open", "closing")
WINDOW_END = dtime(15, 58)


def _hhmm(value: str) -> dtime:
    h, m = value.split(":")
    return dtime(int(h), int(m))


# ------------------------------------------------------------------ storage
def ensure_tables():
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reversal_positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, basket TEXT, symbol TEXT NOT NULL, status TEXT NOT NULL,
                rank INTEGER, r5 REAL, picks_as_of TEXT, entry_order_id TEXT, entry_date TEXT, decision_price REAL,
                notional REAL, fill_price REAL, qty REAL, exit_due TEXT, exit_order_id TEXT, exit_price REAL,
                realized_pl REAL, spy_entry REAL, spy_exit REAL, closed_at TEXT)""")


def rows(where: str = "1=1", params=()) -> list[dict]:
    try:
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(f"SELECT * FROM reversal_positions WHERE {where} ORDER BY id", params)]
    except sqlite3.OperationalError:
        return []


def owned_symbols() -> set:
    return {r["symbol"] for r in rows(f"status IN ({','.join('?' * len(ACTIVE))})", ACTIVE)}


def _update(row_id: int, **fields):
    sets = ", ".join(f"{k}=?" for k in fields)
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute(f"UPDATE reversal_positions SET {sets} WHERE id=?", (*fields.values(), row_id))


# ------------------------------------------------------------------ pick list (written by the research run)
def write_picks(close: pd.DataFrame, f: dict, n: int = 25, path: Path = PICKS_PATH) -> dict:
    """Q1's ranking at the last close: worst 5-day return among stocks above their 200-day average."""
    from research.queue import IDEAS
    q1 = next(i for i in IDEAS if i.id == "Q1")
    score = q1.signal(f).iloc[-1].dropna().sort_values(ascending=False)
    last = close.iloc[-1]
    picks = [{"symbol": s, "r5": float(f["r5"].iloc[-1][s]), "price": float(last[s])} for s in score.index[:n]]
    out = {"idea": "Q1", "as_of": str(close.index[-1])[:10], "generated": datetime.now().isoformat(timespec="seconds"),
           "picks": picks}
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def load_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ rules (pure, unit-tested)
def previous_session(today: date, sessions: list[date]) -> date:
    before = [d for d in sessions if d < today]
    return max(before) if before else (pd.bdate_range(end=today - timedelta(days=1), periods=1)[0].date())


def gate(picks: dict | None, research: dict | None, today: date, sessions: list[date]) -> tuple[bool, str]:
    """Whether a new basket may be bought today, and why not."""
    if not picks or not picks.get("picks"):
        return False, "no pick list yet (the research run writes it each weekday evening)"
    want = previous_session(today, sessions)
    if str(picks.get("as_of")) != want.isoformat():
        return False, f"pick list is from {picks.get('as_of')}, expected {want.isoformat()}"
    if config.REVERSAL_REQUIRE_EDGE:
        q1 = next((i for i in (research or {}).get("ideas", []) if i.get("id") == "Q1"), None)
        edge = ((q1 or {}).get("holdout") or {}).get("edge")
        if edge is None:
            return False, "no research verdict for Q1 yet"
        if edge <= 0:
            return False, f"Q1's held-out edge vs SPY turned negative ({edge * 100:+.2f}% per period)"
    return True, ""


def in_window(now: dtime) -> bool:
    return _hhmm(config.REVERSAL_TRADE_AFTER) <= now < WINDOW_END


def basket_budget(equity: float, buying_power: float, n: int) -> float:
    total = min(equity * config.REVERSAL_BUDGET_FRACTION, buying_power * 0.95)
    return round(max(0.0, total) / max(1, n), 2)


def choose(picks: list[dict], exclude: set, n: int) -> list[dict]:
    out = []
    for i, p in enumerate(picks, 1):
        if p["symbol"] not in exclude:
            out.append({**p, "rank": i})
        if len(out) >= n:
            break
    return out


def nth_session_after(start: date, n: int, sessions: list[date]) -> date:
    days = sorted(d for d in sessions if d > start)
    if len(days) >= n:
        return days[n - 1]
    return pd.bdate_range(start + timedelta(days=1), periods=n)[-1].date()


def baskets(table: list[dict]) -> pd.DataFrame:
    """One row per basket: cost, P&L, return, SPY over the same dates, edge. Open baskets use `value_now`."""
    if not table:
        return pd.DataFrame()
    df = pd.DataFrame(table)
    out = []
    for b, g in df.groupby("basket"):
        g = g[g["fill_price"].notna()]
        if g.empty:
            continue
        cost = float((g["fill_price"] * g["qty"]).sum())
        closed = g["status"].eq("closed").all()
        if closed:
            value = float((g["exit_price"].fillna(g["fill_price"]) * g["qty"]).sum())
        else:
            value = float(g.get("value_now", pd.Series(dtype=float)).fillna(g["fill_price"] * g["qty"]).sum())
        spy_in, spy_out = g["spy_entry"].dropna(), g["spy_exit"].dropna()
        spy_ret = (float(spy_out.mean()) / float(spy_in.mean()) - 1) if closed and len(spy_in) and len(spy_out) else None
        ret = value / cost - 1 if cost else 0.0
        out.append({"basket": b, "sell_on": g["exit_due"].max(), "names": int(len(g)), "status": "closed" if closed else "open",
                    "cost": cost, "value": value, "pnl": value - cost, "ret": ret, "spy": spy_ret,
                    "edge": None if spy_ret is None else ret - spy_ret})
    return pd.DataFrame(out).sort_values("basket")


# ------------------------------------------------------------------ strategy
class ReversalStrategy:
    def __init__(self, trading_client, data_client, log):
        self.client = trading_client
        self.data = data_client
        self.log = log
        self._said = {}
        self._cal = (None, [])
        ensure_tables()

    def _once(self, key: str, today: str, msg: str):
        if self._said.get(key) != today:
            self._said[key] = today
            self.log(msg)

    def sessions(self, today: date) -> list[date]:
        if self._cal[0] != today:
            try:
                from alpaca.trading.requests import GetCalendarRequest
                cal = self.client.get_calendar(GetCalendarRequest(start=today - timedelta(days=15),
                                                                  end=today + timedelta(days=30)))
                self._cal = (today, [c.date for c in cal])
            except Exception:
                self._cal = (today, [])
        return self._cal[1]

    def _latest_price(self, symbol: str) -> float:
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockLatestTradeRequest
        feed = DataFeed.SIP if config.DATA_FEED == "sip" else DataFeed.IEX
        trade = self.data.get_stock_latest_trade(StockLatestTradeRequest(symbol_or_symbols=symbol, feed=feed))
        return float(trade[symbol].price)

    def _spy(self) -> float | None:
        try:
            return self._latest_price("SPY")
        except Exception:
            return None

    def tick(self, account, clock, can_open_entries: bool):
        if not config.REVERSAL_ENABLED:
            return
        now_et = pd.Timestamp(clock.timestamp).tz_convert(ET)
        today = now_et.date()
        self._manage_orders()
        if not clock.is_open:
            return
        active = rows(f"status IN ({','.join('?' * len(ACTIVE))})", ACTIVE)
        sessions = self.sessions(today)
        ok, why = gate(load_json(PICKS_PATH), load_json(QUEUE_PATH), today, sessions)
        held = len({r["basket"] for r in active})
        self._once("status", today.isoformat(),
                   f"Reversal (Q1 paper test): {'holding a basket' if held else 'no basket'}; new baskets "
                   + ("open" if ok and can_open_entries else f"paused ({why or 'account limits or order routing off'})"))
        if not in_window(now_et.time()):
            return
        due = [r for r in active if r["status"] == "open" and date.fromisoformat(r["exit_due"]) <= today]
        if due:
            self._sell(due)
            return
        if active or not (ok and can_open_entries):
            return
        if rows("basket=?", (today.isoformat(),)):
            return  # already bought (and maybe sold) a basket today
        self._buy_basket(account, today, sessions)

    def _manage_orders(self):
        for row in rows("status IN ('pending','closing')"):
            oid = row["entry_order_id"] if row["status"] == "pending" else row["exit_order_id"]
            try:
                order = self.client.get_order_by_id(oid)
            except Exception as exc:
                self.log(f"Could not check Reversal order for {row['symbol']}: {exc}")
                continue
            status = str(getattr(order.status, "value", order.status))
            qty, fill = float(order.filled_qty or 0), float(order.filled_avg_price or 0)
            if row["status"] == "pending":
                if status == "filled" or (status in ("canceled", "expired", "rejected") and qty > 0):
                    _update(row["id"], status="open", fill_price=fill, qty=qty)
                elif status in ("canceled", "expired", "rejected"):
                    _update(row["id"], status="cancelled")
                    self.log(f"Reversal buy for {row['symbol']} {status}")
            elif status == "filled":
                pl = (fill - row["fill_price"]) * row["qty"] if row["fill_price"] else None
                _update(row["id"], status="closed", exit_price=fill, realized_pl=pl,
                        closed_at=datetime.now().isoformat(timespec="seconds"))
            elif status in ("canceled", "expired", "rejected"):
                _update(row["id"], status="open", exit_order_id=None)  # retry next tick

    def _sell(self, due: list[dict]):
        spy = self._spy()
        sold = 0
        for row in due:
            try:
                order = self.client.close_position(row["symbol"])
            except Exception as exc:
                if "position not found" in str(exc).lower() or "404" in str(exc):
                    _update(row["id"], status="closed", closed_at=datetime.now().isoformat(timespec="seconds"),
                            exit_price=row["fill_price"], spy_exit=spy)
                    self.log(f"Reversal: {row['symbol']} was no longer held; marked closed")
                else:
                    self.log(f"Reversal sell failed for {row['symbol']} (will retry): {exc}")
                continue
            _update(row["id"], status="closing", exit_order_id=str(order.id), spy_exit=spy)
            sold += 1
        if sold:
            self.log(f"REVERSAL SELL: basket {due[0]['basket']} ({sold} names) after "
                     f"{config.REVERSAL_HOLD_SESSIONS} sessions")

    def _buy_basket(self, account, today: date, sessions: list[date]):
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest
        import uptrend
        picks = load_json(PICKS_PATH) or {}
        positions = {p.symbol for p in self.client.get_all_positions()}
        exclude = positions | uptrend.owned_symbols() | uptrend._momentum_symbols() | set(config.TARGET_WATCHLIST)
        chosen = choose(picks.get("picks", []), exclude, config.REVERSAL_TOP_N)
        if not chosen:
            self._once("nopicks", today.isoformat(), "Reversal: every pick is already held by another strategy")
            return
        each = basket_budget(float(account.equity), float(getattr(account, "buying_power", account.cash) or 0),
                             config.REVERSAL_TOP_N)
        if each < config.REVERSAL_MIN_ORDER_USD:
            self._once("budget", today.isoformat(), f"Reversal: ${each:,.2f} per name is below the minimum order")
            return
        due = nth_session_after(today, config.REVERSAL_HOLD_SESSIONS, sessions)
        spy = self._spy()
        bought = []
        for p in chosen:
            sym = p["symbol"]
            try:
                asset = self.client.get_asset(sym)
                price = self._latest_price(sym)
                if not getattr(asset, "tradable", False):
                    continue
                if getattr(asset, "fractionable", False):
                    req = MarketOrderRequest(symbol=sym, notional=each, side=OrderSide.BUY, time_in_force=TimeInForce.DAY)
                else:
                    qty = int(each // price)
                    if qty < 1:
                        continue
                    req = MarketOrderRequest(symbol=sym, qty=qty, side=OrderSide.BUY, time_in_force=TimeInForce.DAY)
                order = self.client.submit_order(req)
            except Exception as exc:
                self.log(f"Reversal skipped {sym}: {exc}")
                continue
            with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
                conn.execute(
                    "INSERT INTO reversal_positions (basket, symbol, status, rank, r5, picks_as_of, entry_order_id, "
                    "entry_date, decision_price, notional, exit_due, spy_entry) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (today.isoformat(), sym, "pending", p["rank"], p.get("r5"), picks.get("as_of"), str(order.id),
                     today.isoformat(), price, each, due.isoformat(), spy))
            bought.append(f"{sym} ({p.get('r5', 0) * 100:+.1f}% 5d)")
        if bought:
            self.log(f"REVERSAL BUY: basket of {len(bought)} at ${each:,.2f} each, sell on {due.isoformat()}: "
                     + ", ".join(bought))
