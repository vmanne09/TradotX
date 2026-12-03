"""Ticker Lookup cache: each ticker is assessed once per trading day, at the 9:45 ET morning snapshot.

A lookup (daily bars -> levels and checklist, 5-year history -> odds) is stored in SQLite with an expiry at the
next 9:45 ET, 15 minutes after the open. Between 9:45 and 10:00 the bot re-assesses every saved ticker
(main.maybe_snapshot_lookups); a search before then reads the stored result instead of recomputing it, and a
search for a new ticker is assessed as of that moment. The same table feeds the "Recent lookups" side table,
newest search first.
"""
import json
import pickle
import sqlite3
from datetime import datetime, timezone

import pandas as pd

import database

ET = "America/New_York"


def ensure_tables():
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ticker_lookups (
                symbol TEXT PRIMARY KEY, searched_at TEXT, computed_at TEXT, fresh_until TEXT,
                close REAL, zone_low REAL, zone_high REAL, target REAL, stop REAL, tone TEXT,
                checks TEXT, payload BLOB)""")


def _now() -> datetime:
    return datetime.now(timezone.utc)


SNAPSHOT_DELAY = pd.Timedelta(minutes=15)  # saved lookups refresh 15 minutes into the session (9:45 ET)


def next_refresh(next_open, is_open: bool = False, now: datetime | None = None) -> datetime:
    """When a lookup made now goes stale: the next morning snapshot, 9:45 ET. Before 9:45 on a trading day that's
    today's; otherwise the next session's (from Alpaca's clock), or 9:45 ET on the next weekday without a clock."""
    now_et = pd.Timestamp(now or _now()).tz_convert(ET)
    day = now_et.normalize()
    snap_today = day + pd.Timedelta(hours=9, minutes=30) + SNAPSHOT_DELAY
    nxt = None
    if next_open:
        try:
            nxt = pd.Timestamp(next_open).tz_convert(ET)
        except Exception:
            nxt = None
    trading_today = is_open or (nxt is not None and nxt.normalize() == day)
    if trading_today and now_et < snap_today:
        return snap_today.tz_convert("UTC").to_pydatetime()
    if nxt is not None and nxt > now_et:
        return (nxt + SNAPSHOT_DELAY).tz_convert("UTC").to_pydatetime()
    if now_et >= snap_today or day.weekday() >= 5:
        day += pd.Timedelta(days=1)
    while day.weekday() >= 5:
        day += pd.Timedelta(days=1)
    return (day + pd.Timedelta(hours=9, minutes=30) + SNAPSHOT_DELAY).tz_convert("UTC").to_pydatetime()


def get(symbol: str, now: datetime | None = None):
    """The stored lookup if it's still fresh (and mark it as just searched), else None."""
    now = now or _now()
    try:
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            row = conn.execute("SELECT fresh_until, payload FROM ticker_lookups WHERE symbol=?", (symbol,)).fetchone()
            if not row or datetime.fromisoformat(row[0]) <= now:
                return None
            conn.execute("UPDATE ticker_lookups SET searched_at=? WHERE symbol=?", (now.isoformat(), symbol))
        return pickle.loads(row[1])
    except (sqlite3.OperationalError, pickle.UnpicklingError, EOFError, AttributeError, ValueError):
        return None


def put(symbol: str, payload: dict, fresh_until: datetime, now: datetime | None = None, keep_search: bool = False):
    """Store a fresh lookup. payload["a"] is the assessment dict from assessment.assess. keep_search=True (the
    bot's morning snapshot) refreshes the numbers without moving the ticker up the Recent lookups list."""
    ensure_tables()
    now = now or _now()
    a = payload["a"]
    checks = json.dumps([[name, bool(ok)] for name, ok, _ in a["checks"]])
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        searched = now.isoformat()
        if keep_search:
            row = conn.execute("SELECT searched_at FROM ticker_lookups WHERE symbol=?", (symbol,)).fetchone()
            searched = row[0] if row and row[0] else searched
        conn.execute(
            "INSERT OR REPLACE INTO ticker_lookups (symbol, searched_at, computed_at, fresh_until, close, zone_low, "
            "zone_high, target, stop, tone, checks, payload) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (symbol, searched, now.isoformat(), fresh_until.isoformat(), a["close"], a["zone_low"],
             a["zone_high"], a["target"], a["stop"], a["tone"], checks, pickle.dumps(payload)))


def recent(limit: int = 15) -> list[dict]:
    """Most recently searched tickers with their levels, newest first."""
    try:
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT symbol, searched_at, computed_at, fresh_until, close, zone_low, zone_high, "
                                "target, stop, tone, checks FROM ticker_lookups ORDER BY searched_at DESC LIMIT ?",
                                (limit,)).fetchall()
    except sqlite3.OperationalError:
        return []
    out = []
    for r in rows:
        d = dict(r)
        d["checks"] = json.loads(d["checks"] or "[]")
        out.append(d)
    return out


def forget(symbol: str):
    try:
        with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
            conn.execute("DELETE FROM ticker_lookups WHERE symbol=?", (symbol,))
    except sqlite3.OperationalError:
        pass


def short_price(x: float) -> str:
    """Fewest characters that still read clearly: $1,234 · $187 · $42.5 · $3.17."""
    if x is None or x != x:
        return "—"
    if x >= 100:
        return f"${x:,.0f}"
    if x >= 10:
        return f"${x:.1f}"
    return f"${x:.2f}"


def checks_glyphs(checks) -> str:
    """Entry checklist as one glyph per rule, e.g. ✓✓✗✓."""
    return "".join("✓" if ok else "✗" for _, ok in checks)
