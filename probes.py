"""Probe trades: a few small paper trades let through while Swing or Momentum is blocked.

Swing is blocked by the market-stress pause and Momentum by the EV filter, because the evidence says
their trades lose money right now. Probes test that live: when a setup passes every other rule, up to
one probe per strategy per day goes through anyway, sized small and tagged, so the Results tab can
compare what actually happened with what the block predicted.

Daily rules (all relative to account equity):
  * goal  +PROBE_DAILY_GOAL_PCT  (1% = $10 on $1,000): once probes opened today reach it, no more today
  * cap   -PROBE_DAILY_LOSS_PCT  (0.5%): once they lose this much, no more today
  * at most PROBE_MAX_PER_DAY per strategy, PROBE_MAX_OPEN_SWING swing probes held at once
  * size  PROBE_TRADE_FRACTION of equity per probe ($250 on $1,000)
The weekly risk governor still applies to probes; only each strategy's own block is bypassed.
"""
import sqlite3
import time
from datetime import datetime

import pandas as pd

import config
import database
import results

ET = "America/New_York"
STRATEGIES = ("swing", "momentum")
LABELS = {"swing": "Swing", "momentum": "Momentum"}


def ensure_tables():
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS probe_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT, strategy TEXT, symbol TEXT, entry_date TEXT,
                entry_order_id TEXT, price REAL, qty REAL, notional REAL, expected_ret REAL,
                blocked_by TEXT, created_at TEXT)""")


def rows(where: str = "1=1", params=()) -> list[dict]:
    try:
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute(f"SELECT * FROM probe_trades WHERE {where} ORDER BY id", params)]
    except sqlite3.OperationalError:
        return []


def record(strategy: str, symbol: str, order_id: str, price: float, qty: float, blocked_by: str,
           expected_ret: float | None = None, today: str | None = None):
    ensure_tables()
    today = today or pd.Timestamp.now(tz=ET).date().isoformat()
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute(
            "INSERT INTO probe_trades (strategy, symbol, entry_date, entry_order_id, price, qty, notional, "
            "expected_ret, blocked_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (strategy, symbol, today, str(order_id), price, qty, round(price * qty, 2), expected_ret, blocked_by,
             datetime.now().isoformat(timespec="seconds")))
    _CACHE.clear()


def budget(equity: float) -> float:
    return max(0.0, float(equity) * config.PROBE_TRADE_FRACTION)


def decide(strategy: str, pnl_today: float, equity: float, used_today: dict, open_swing: int = 0):
    """(allowed, reason) for one more probe of `strategy` today. Pure: no I/O."""
    if not config.PROBES_ENABLED:
        return False, "probes are off"
    goal, cap = equity * config.PROBE_DAILY_GOAL_PCT, equity * config.PROBE_DAILY_LOSS_PCT
    if pnl_today >= goal:
        return False, f"daily goal reached ({pnl_today:+,.2f} USD of {goal:,.2f})"
    if pnl_today <= -cap:
        return False, f"daily loss cap hit ({pnl_today:+,.2f} USD, cap -{cap:,.2f})"
    if used_today.get(strategy, 0) >= config.PROBE_MAX_PER_DAY:
        return False, f"{LABELS[strategy]} probe already used today"
    if strategy == "swing" and open_swing >= config.PROBE_MAX_OPEN_SWING:
        return False, f"{open_swing} swing probes already open"
    return True, "ok"


# ------------------------------------------------------------------ today's P&L from Alpaca
def _order_dict(o) -> dict:
    """alpaca-py Order object (or raw dict) -> the dict shape results.orders_frame reads."""
    if isinstance(o, dict):
        return o
    val = lambda x: getattr(x, "value", x)  # noqa: E731
    return {"id": str(o.id), "symbol": o.symbol, "side": str(val(o.side)), "filled_qty": o.filled_qty,
            "filled_avg_price": o.filled_avg_price,
            "filled_at": o.filled_at.isoformat() if getattr(o, "filled_at", None) else None,
            "asset_class": str(val(getattr(o, "asset_class", "")))}


def today_pnl(table: pd.DataFrame, today: str) -> float:
    """Sum of P&L for probes opened on `today` (the figure the daily goal and loss cap use)."""
    if table is None or table.empty:
        return 0.0
    return float(table.loc[table["entry_date"] == today, "pnl"].sum())


def pnl_for(probe_rows: list[dict], orders: pd.DataFrame, positions: dict) -> pd.DataFrame:
    """One row per probe: realized P&L from matched fills plus unrealized on what's still held.
    orders: results.orders_frame output; positions: {symbol: {"qty", "unrealized_pl"}}."""
    trips = results.round_trips(orders)
    out = []
    for p in probe_rows:
        t = trips[(trips["symbol"] == p["symbol"])
                  & (trips["entry_time"].map(lambda x: x.date().isoformat()) == p["entry_date"])] if len(trips) else trips
        realized = float(t["pnl"].sum()) if len(t) else 0.0
        sold_qty = float(t["qty"].sum()) if len(t) else 0.0
        pos = positions.get(p["symbol"]) or {}
        held = float(pos.get("qty") or 0) > 0 and sold_qty < float(p["qty"] or 0) - 1e-9
        unrealized = float(pos.get("unrealized_pl") or 0) if held else 0.0
        entry = float(t["entry"].iloc[0]) if len(t) else float(p["price"] or 0)
        exit_px = float((t["exit"] * t["qty"]).sum() / sold_qty) if sold_qty else None
        status = "open" if held else ("closed" if sold_qty else "pending")
        pnl = realized + unrealized
        cost = entry * float(p["qty"] or 0)
        out.append({**p, "status": status, "entry": entry, "exit": exit_px, "realized": realized,
                    "unrealized": unrealized, "pnl": pnl, "ret": pnl / cost if cost else 0.0})
    return pd.DataFrame(out)


_CACHE: dict = {}


def status(trading_client, equity: float, held_symbols=None, today: str | None = None, max_age: float = 60) -> dict:
    """Today's probe state for the bot (cached for `max_age` seconds; the momentum loop ticks every few)."""
    today = today or pd.Timestamp.now(tz=ET).date().isoformat()
    hit = _CACHE.get(today)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    todays = rows("entry_date=?", (today,))
    pnl = 0.0
    if todays:
        try:
            from alpaca.trading.enums import QueryOrderStatus
            from alpaca.trading.requests import GetOrdersRequest
            start = pd.Timestamp(today, tz=ET).tz_convert("UTC").to_pydatetime()
            orders = trading_client.get_orders(GetOrdersRequest(
                status=QueryOrderStatus.CLOSED, after=start, limit=500, symbols=sorted({r["symbol"] for r in todays})))
            positions = {p.symbol: {"qty": p.qty, "unrealized_pl": p.unrealized_pl}
                         for p in trading_client.get_all_positions()}
            frame = results.orders_frame([_order_dict(o) for o in orders])
            pnl = float(pnl_for(todays, frame, positions)["pnl"].sum())
        except Exception:
            pnl = 0.0  # can't price them right now: count/caps still apply
    used = {s: sum(1 for r in todays if r["strategy"] == s) for s in STRATEGIES}
    held = set(held_symbols or ())
    open_swing = sum(1 for r in rows("strategy='swing'") if r["symbol"] in held)
    st_ = {"today": today, "pnl": pnl, "used": used, "open_swing": open_swing, "equity": float(equity)}
    st_["allow"] = {s: decide(s, pnl, float(equity), used, open_swing) for s in STRATEGIES}
    _CACHE.clear()
    _CACHE[today] = (time.time(), st_)
    return st_
