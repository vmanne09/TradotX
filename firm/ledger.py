"""Back office: persists day state, decisions and trades so a restart never resets risk limits."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from typing import Optional

from firm.models import DayState

SCHEMA = """
CREATE TABLE IF NOT EXISTS firm_days (
    date TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS firm_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    agent TEXT NOT NULL,
    symbol TEXT,
    action TEXT NOT NULL,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS firm_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    strategy TEXT,
    qty REAL NOT NULL,
    entry REAL NOT NULL,
    stop REAL,
    target REAL,
    order_id TEXT,
    opened_at TEXT,
    exit_price REAL,
    closed_at TEXT,
    pnl REAL,
    exit_reason TEXT
);
"""


class Ledger:
    def __init__(self, path: str = "tradotx_firm.db"):
        self.conn = sqlite3.connect(path, timeout=30)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    # ---- Day state ---------------------------------------------------------------
    def load_day(self, date: str) -> Optional[DayState]:
        row = self.conn.execute("SELECT state_json FROM firm_days WHERE date=?", (date,)).fetchone()
        return DayState(**json.loads(row[0])) if row else None

    def get_or_create_day(self, date: str, equity: float) -> DayState:
        day = self.load_day(date)
        if day is None:
            day = DayState(date=date, start_equity=float(equity))
            self.save_day(day)
        return day

    def save_day(self, day: DayState) -> None:
        self.conn.execute(
            "INSERT INTO firm_days (date, state_json) VALUES (?, ?) "
            "ON CONFLICT(date) DO UPDATE SET state_json=excluded.state_json, updated_at=CURRENT_TIMESTAMP",
            (day.date, json.dumps(asdict(day), default=str)),
        )
        self.conn.commit()

    # ---- Audit trail ---------------------------------------------------------------
    def log(self, ts, agent: str, action: str, symbol: str | None = None, detail: str = "") -> None:
        self.conn.execute(
            "INSERT INTO firm_decisions (ts, agent, symbol, action, detail) VALUES (?, ?, ?, ?, ?)",
            (str(ts), agent, symbol, action, detail),
        )
        self.conn.commit()

    # ---- Trades ----------------------------------------------------------------------
    def open_trade(self, date, ticket, order_id, opened_at) -> int:
        cur = self.conn.execute(
            "INSERT INTO firm_trades (date, symbol, strategy, qty, entry, stop, target, order_id, opened_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (date, ticket.symbol, ticket.strategy, ticket.qty, ticket.entry, ticket.stop, ticket.target,
             order_id, str(opened_at)),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def close_trade(self, symbol: str, exit_price: float, pnl: float, closed_at, reason: str) -> None:
        row = self.conn.execute(
            "SELECT id FROM firm_trades WHERE symbol=? AND closed_at IS NULL ORDER BY id DESC LIMIT 1", (symbol,)
        ).fetchone()
        if row is None:
            return
        self.conn.execute(
            "UPDATE firm_trades SET exit_price=?, pnl=?, closed_at=?, exit_reason=? WHERE id=?",
            (exit_price, pnl, str(closed_at), reason, row[0]),
        )
        self.conn.commit()

    def trades(self, date: str | None = None):
        q = "SELECT date, symbol, strategy, qty, entry, stop, target, exit_price, pnl, exit_reason, opened_at, closed_at FROM firm_trades"
        args = ()
        if date:
            q += " WHERE date=?"
            args = (date,)
        cols = ["date", "symbol", "strategy", "qty", "entry", "stop", "target", "exit_price", "pnl",
                "exit_reason", "opened_at", "closed_at"]
        return [dict(zip(cols, r)) for r in self.conn.execute(q + " ORDER BY id", args).fetchall()]
