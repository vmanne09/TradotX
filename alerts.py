"""Bot Logs triage: which log lines need the user's attention, and which they've already seen.

"Attention" lines are the ones worth a look: errors and failures, orders blocked or skipped, the bot restarting,
and the weekly risk governor locking new buys. Routine status lines (scans, "Swing check", "Stress pause ON",
which repeats every cycle) never count. The newest attention line the user has marked as seen is remembered in
SQLite, so the counter survives dashboard restarts.
"""
import re
import sqlite3

import database

ATTENTION = re.compile(
    r"error|failed|exception|traceback|rejected|blocked by compliance|exit order blocked|insufficient|"
    r"limit exceeded|denied|engine online|profit-locked|drawdown-brake|stop breached|initial stop",
    re.IGNORECASE)
TRADE = re.compile(r"\b(BUY|SELL|FILLED|exited|ENTRY|EXIT|PROBE)\b|order_id=", re.IGNORECASE)
ROUTINE = re.compile(r"^(Swing check|Market scan|Strategy Evaluation Pulse)", re.IGNORECASE)
WINDOW_DAYS = 7
KEY = "logs_seen_id"


def kind(message: str) -> str:
    """'attention', 'trade' or 'routine' for one log line."""
    m = message or ""
    if ROUTINE.search(m.strip("⚠️🛑🧯🧪🔬 ")):
        return "routine"
    if ATTENTION.search(m):
        return "attention"
    if TRADE.search(m):
        return "trade"
    return "routine"


def _ensure(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS ui_state (key TEXT PRIMARY KEY, value TEXT)")


def seen_id() -> int:
    try:
        with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
            _ensure(conn)
            row = conn.execute("SELECT value FROM ui_state WHERE key=?", (KEY,)).fetchone()
        return int(row[0]) if row else 0
    except (sqlite3.Error, ValueError):
        return 0


def mark_seen(up_to_id: int):
    with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
        _ensure(conn)
        conn.execute("INSERT OR REPLACE INTO ui_state (key, value) VALUES (?, ?)", (KEY, str(int(up_to_id))))


def unseen(limit: int = 500) -> list[dict]:
    """Attention lines from the last WINDOW_DAYS that are newer than the last 'mark as seen', newest first."""
    last = seen_id()
    try:
        with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
            rows = conn.execute(
                "SELECT id, timestamp, message FROM bot_logs WHERE id > ? AND timestamp >= datetime('now', ?) "
                "ORDER BY id DESC LIMIT ?", (last, f"-{WINDOW_DAYS} day", limit)).fetchall()
    except sqlite3.Error:
        return []
    return [{"id": i, "timestamp": t, "message": m} for i, t, m in rows if kind(m) == "attention"]
