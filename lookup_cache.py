"""Ticker Lookup cache: each ticker is computed once per trading day.

A lookup (daily bars -> levels and checklist, 5-year history -> odds) is stored in SQLite with an expiry
at the next market open. Searching the same ticker again before then reads the stored result instead
of re-downloading and recomputing it; the first search after the open refreshes it. The same table
feeds the "Recent lookups" side table, newest search first.
"""
import json
import pickle
import sqlite3
from datetime import datetime, time as dtime, timezone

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


def next_refresh(next_open, now: datetime | None = None) -> datetime:
    """When a lookup made now goes stale: the next market open (from Alpaca's clock), or, if that's
    unavailable, 09:30 ET on the next weekday."""
    if next_open:
        try:
            return pd.Timestamp(next_open).tz_convert("UTC").to_pydatetime()
        except Exception:
            pass
    now_et = pd.Timestamp(now or _now()).tz_convert(ET)
    day = now_et.normalize()
    if now_et.time() >= dtime(9, 30) or day.weekday() >= 5:
        day += pd.Timedelta(days=1)
    while day.weekday() >= 5:
        day += pd.Timedelta(days=1)
    return (day + pd.Timedelta(hours=9, minutes=30)).tz_convert("UTC").to_pydatetime()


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


def put(symbol: str, payload: dict, fresh_until: datetime, now: datetime | None = None):
    """Store a fresh lookup. payload["a"] is the assessment dict from assessment.assess."""
    ensure_tables()
    now = now or _now()
    a = payload["a"]
    checks = json.dumps([[name, bool(ok)] for name, ok, _ in a["checks"]])
    with sqlite3.connect(database.DB_NAME, timeout=30) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO ticker_lookups (symbol, searched_at, computed_at, fresh_until, close, zone_low, "
            "zone_high, target, stop, tone, checks, payload) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (symbol, now.isoformat(), now.isoformat(), fresh_until.isoformat(), a["close"], a["zone_low"],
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
