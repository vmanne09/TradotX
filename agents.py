"""Live agent board: each trading agent's state and its single best setup right now.

The bot runs the agents; the dashboard is a separate process. Each bot cycle every agent writes one row here
(state, why, and its #1 pick with how it found it), and the Bot Logs tab reads the table every few seconds.
A row older than STALE_SEC means the bot stopped reporting.
"""
import json
import sqlite3
import time

import database

STALE_SEC = 180

# Display order, names and how each agent finds a setup (shown on its card).
AGENTS = [
    ("swing", "Swing", "Scans the watchlist every 30s: RSI in its buy band, RSI turning up, volume above normal, "
                       "price in an uptrend. Ranks passing stocks by volume."),
    ("momentum", "Momentum", "Sweeps the whole market for gappers 09:30–11:00 ET: up on the day, above VWAP, near "
                             "the day's high, liquid, and with a positive historical edge for that gap size."),
    ("uptrend", "Steady Uptrend", "Nightly ranking of stocks with a strong 12-month climb and low volatility, "
                                  "above their 200-day average. Buys the top names after 9:45 ET."),
    ("reversal", "Reversal (Q1)", "Buys the stocks that fell most over 5 days while still above their 200-day "
                                  "average, after 3:45 PM ET, and sells them 5 sessions later."),
    ("crypto", "Crypto", "Every 5 minutes, 24/7: pairs up on the day breaking their 4-hour high on rising volume "
                         "with a tight spread."),
    ("probes", "Probes", "Lets one small trade through when another agent's setup is blocked (EV filter or market "
                         "stress), to keep measuring whether the block is right."),
]
NAMES = {k: n for k, n, _ in AGENTS}

# state -> (label, tone): hunting/ready are active, holding means it owns its picks, paused/waiting/off are idle.
STATES = {"ready": ("Setup found", "good"), "hunting": ("Scanning", "info"), "holding": ("Holding", "good"),
          "waiting": ("Waiting", "neutral"), "paused": ("Paused", "warn"), "off": ("Off", "neutral"),
          "error": ("Error", "bad")}


def _ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS agent_status (
        agent TEXT PRIMARY KEY, state TEXT, detail TEXT, symbol TEXT, setup TEXT, metric TEXT,
        holding INTEGER, extra TEXT, updated REAL)""")


def publish(agent: str, state: str, detail: str = "", pick: dict | None = None, holding: int = 0,
            extra: dict | None = None, now: float | None = None):
    """Record one agent's state. `pick` = {"symbol", "setup", "metric"} for its #1 setup, or None."""
    pick = pick or {}
    try:
        with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
            _ensure(conn)
            conn.execute("INSERT OR REPLACE INTO agent_status VALUES (?,?,?,?,?,?,?,?,?)",
                         (agent, state, detail, pick.get("symbol"), pick.get("setup"), pick.get("metric"),
                          int(holding), json.dumps(extra or {}), now or time.time()))
    except sqlite3.Error:
        pass  # the board is informational; never let it stop a trading cycle


def snapshot(now: float | None = None) -> list[dict]:
    """Every known agent in display order, with `stale` set when the bot hasn't reported recently."""
    now = now or time.time()
    try:
        with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
            _ensure(conn)
            conn.row_factory = sqlite3.Row
            got = {r["agent"]: dict(r) for r in conn.execute("SELECT * FROM agent_status")}
    except sqlite3.Error:
        got = {}
    out = []
    for key, name, how in AGENTS:
        r = got.get(key) or {"state": "waiting", "detail": "No report from the bot yet.", "symbol": None,
                             "setup": None, "metric": None, "holding": 0, "extra": "{}", "updated": None}
        r = {**r, "agent": key, "name": name, "how": how}
        r["age"] = None if r["updated"] is None else now - r["updated"]
        r["stale"] = r["age"] is None or r["age"] > STALE_SEC
        try:
            r["extra"] = json.loads(r.get("extra") or "{}")
        except ValueError:
            r["extra"] = {}
        out.append(r)
    return out


def manager(now: float | None = None) -> dict | None:
    """Account-wide entry gate the swing cycle reports (weekly limits, risk mode, market stress); None if stale."""
    try:
        with sqlite3.connect(database.DB_NAME, timeout=10) as conn:
            _ensure(conn)
            row = conn.execute("SELECT extra, updated FROM agent_status WHERE agent='manager'").fetchone()
    except sqlite3.Error:
        return None
    if not row or (now or time.time()) - (row[1] or 0) > STALE_SEC * 10:  # swing reports every 15 min when closed
        return None
    try:
        return json.loads(row[0] or "{}")
    except ValueError:
        return None


def best_swing(setups: list[dict]) -> dict | None:
    """The swing agent's #1 setup: strongest volume among stocks passing every buy check."""
    if not setups:
        return None
    s = max(setups, key=lambda x: x["rvol"])
    return {"symbol": s["symbol"], "setup": f"Every buy check passes · {s['regime']} regime",
            "metric": f"${s['price']:,.2f} · RSI {s['rsi']:.0f} · volume {s['rvol']:.1f}× normal"}
