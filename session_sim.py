"""Session simulator: what the momentum rules would have made today, split into 4 trading sessions.

No orders are placed and the Alpaca paper account isn't touched. After each close the bot replays that
day's real 1-minute bars (research/momentum_replay.py, the same filters, entries, stops, targets and
costs as the live momentum strategy) four times, once per 90-minute entry window:

    Morning 09:32-11:00 · Late morning 11:00-12:30 · Midday 12:30-14:00 · Afternoon 14:00-15:30

Each session is its own what-if scenario with a simulated account of SIM_EQUITY: its own trade and
position caps, and the live sizing (MOMENTUM_BUDGET_FRACTION of the account per trade, whole shares).
Every position still exits by the momentum flatten time. "4 sessions" is the sum of the four.
The live EV filter isn't applied, so these are the raw rules.
"""
import sqlite3
from datetime import date, datetime

import pandas as pd

import config
import database

ET = "America/New_York"
SESSIONS = [  # (key, name, entry start, entry end), all ET
    ("S1", "Morning", "09:32", "11:00"),
    ("S2", "Late morning", "11:00", "12:30"),
    ("S3", "Midday", "12:30", "14:00"),
    ("S4", "Afternoon", "14:00", "15:30"),
]
NAMES = {k: n for k, n, _, _ in SESSIONS}
READY_AFTER = (16, 20)  # ET: free SIP data is 15+ minutes old and the day's bars are final


def ensure_tables():
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sim_days (
                day TEXT PRIMARY KEY, equity REAL, trades INTEGER, pnl REAL, ran_at TEXT)""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sim_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, session TEXT, symbol TEXT,
                entry_time TEXT, exit_time TEXT, entry REAL, exit REAL, shares INTEGER, reason TEXT,
                ret REAL, pnl REAL, gap REAL)""")


def _query(sql: str, params=()) -> pd.DataFrame:
    try:
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            return pd.read_sql_query(sql, conn, params=params)
    except (sqlite3.OperationalError, pd.errors.DatabaseError):  # tables not created yet
        return pd.DataFrame()


def days() -> pd.DataFrame:
    return _query("SELECT * FROM sim_days ORDER BY day")


def trades(day: str | None = None) -> pd.DataFrame:
    if day:
        return _query("SELECT * FROM sim_trades WHERE day=? ORDER BY entry_time", (day,))
    return _query("SELECT * FROM sim_trades ORDER BY day, entry_time")


def shares_for(entry: float, equity: float) -> int:
    """Live momentum sizing (momentum.plan_order): a fixed slice of the account, whole shares."""
    if not entry or entry <= 0:
        return 0
    return int(equity * config.MOMENTUM_BUDGET_FRACTION // entry)


def to_rows(variant_trades: dict, equity: float) -> list[dict]:
    """Replay output {session key: trades DataFrame} -> filled trades with share counts and $ P&L."""
    out = []
    for key, df in variant_trades.items():
        if df is None or df.empty:
            continue
        for t in df[df["filled"] == True].itertuples(index=False):  # noqa: E712 (column holds bools)
            n = shares_for(t.entry, equity)
            if n <= 0:
                continue
            out.append({"day": pd.Timestamp(t.date).date().isoformat(), "session": key, "symbol": t.symbol,
                        "entry_time": pd.Timestamp(t.entry_time).isoformat(),
                        "exit_time": pd.Timestamp(t.exit_time).isoformat(),
                        "entry": float(t.entry), "exit": float(t.exit), "shares": n, "reason": t.reason,
                        "ret": float(t.ret), "pnl": round(n * (t.exit - t.entry), 2), "gap": float(t.gap)})
    return out


def save(rows: list[dict], replayed_days, equity: float):
    """Store one replay. Days with no trades are recorded too, so they read as $0, not as missing."""
    ensure_tables()
    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        for d in replayed_days:
            d = pd.Timestamp(d).date().isoformat()
            mine = [r for r in rows if r["day"] == d]
            conn.execute("DELETE FROM sim_trades WHERE day=?", (d,))
            conn.executemany(
                "INSERT INTO sim_trades (day, session, symbol, entry_time, exit_time, entry, exit, shares, reason, "
                "ret, pnl, gap) VALUES (:day, :session, :symbol, :entry_time, :exit_time, :entry, :exit, :shares, "
                ":reason, :ret, :pnl, :gap)", mine)
            conn.execute("INSERT OR REPLACE INTO sim_days (day, equity, trades, pnl, ran_at) VALUES (?, ?, ?, ?, ?)",
                         (d, equity, len(mine), round(sum(r["pnl"] for r in mine), 2), now))


def latest_ready_day(now_et: pd.Timestamp | None = None) -> date:
    """Today once its bars are final (after 16:20 ET), else yesterday."""
    now_et = now_et or pd.Timestamp.now(tz=ET)
    ready = (now_et.hour, now_et.minute) >= READY_AFTER
    return (now_et.normalize() - pd.Timedelta(days=0 if ready else 1)).date()


def run(lookback_days: int | None = None, equity: float | None = None, log=print) -> int:
    """Simulate every trading day in the last `lookback_days` that isn't stored yet. Returns days added."""
    from research import momentum_replay as mr
    lookback_days = lookback_days or config.SIM_LOOKBACK_DAYS
    equity = equity or config.SIM_EQUITY
    done = {date.fromisoformat(d) for d in days().get("day", [])}
    variants = {k: mr.Params(entry_start=a, entry_end=b) for k, _, a, b in SESSIONS}
    end = latest_ready_day()
    todo = [d for d in _sessions(end, lookback_days) if d not in done]
    if not todo:
        return 0
    out = mr.run_variants(variants, days=lookback_days, equity=equity, end=end, skip_days=done, log=log)
    save(to_rows(out, equity), todo, equity)  # days with no setups produce no rows but still count
    return len(todo)


def _sessions(end: date, n: int) -> list[date]:
    """The last n exchange sessions up to `end` (Alpaca calendar; weekdays if that fails)."""
    try:
        from alpaca.trading.client import TradingClient
        from alpaca.trading.requests import GetCalendarRequest
        client = TradingClient(config.API_KEY, config.SECRET_KEY, paper=config.ALPACA_PAPER)
        cal = client.get_calendar(GetCalendarRequest(start=end - pd.Timedelta(days=int(n * 1.6) + 10), end=end))
        sessions = [c.date for c in cal]
    except Exception:
        sessions = [d.date() for d in pd.bdate_range(end=end, periods=n)]
    return sessions[-n:]


def summary(trade_rows: pd.DataFrame, day_rows: pd.DataFrame) -> pd.DataFrame:
    """Per session plus '4 sessions': days, trades, win rate, total $, average $ per day, best/worst day."""
    n_days = len(day_rows)
    out = []
    keys = [(k, NAMES[k]) for k, *_ in SESSIONS] + [(None, "4 sessions")]
    for key, name in keys:
        g = trade_rows if key is None else trade_rows[trade_rows["session"] == key] if len(trade_rows) else trade_rows
        per_day = (g.groupby("day")["pnl"].sum().reindex(day_rows["day"], fill_value=0.0)
                   if n_days else pd.Series(dtype=float))
        out.append({"Session": name, "Days": n_days, "Trades": len(g),
                    "Win rate": float((g["pnl"] > 0).mean()) if len(g) else float("nan"),
                    "Total $": float(g["pnl"].sum()) if len(g) else 0.0,
                    "Avg $ per day": float(per_day.mean()) if n_days else 0.0,
                    "Green days": int((per_day > 0).sum()) if n_days else 0,
                    "Best day": float(per_day.max()) if n_days else 0.0,
                    "Worst day": float(per_day.min()) if n_days else 0.0})
    return pd.DataFrame(out)
