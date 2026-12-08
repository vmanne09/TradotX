"""Which US stock trading session is live: 23/5 trading (since Dec 6, 2026).

Sessions, Eastern time, on trading days:
    pre-market   04:00 - 09:30
    regular      09:30 - 16:00   (earlier close on half days)
    after-hours  16:00 - 20:00
    overnight    20:00 - 04:00   belongs to the NEXT trading day (Sunday evening opens Monday's)

Nasdaq and NYSE Arca run the overnight session from 21:00, after a maintenance hour; Alpaca fills 20:00-21:00
through its overnight venues, so for this app the overnight session starts at 20:00. Outside regular hours only
limit orders work, prices move on far less trading, and Alpaca's stop orders don't trigger. TradotX's strategies
trade the regular session only; the extra sessions show up as prices, not as bot trades.
"""
from datetime import date, datetime, time as dtime, timedelta

import pandas as pd

ET = "America/New_York"
PRE_START, REG_START, REG_END, AFTER_END = dtime(4, 0), dtime(9, 30), dtime(16, 0), dtime(20, 0)
LABELS = {"regular": "Regular session", "pre": "Pre-market", "after": "After-hours", "overnight": "Overnight",
          "closed": "Closed"}


def session(now, days: dict) -> str:
    """'regular' | 'pre' | 'after' | 'overnight' | 'closed' at `now`.

    days: {date: (open, close[, after-hours end])} for trading days, from Alpaca's calendar; must cover today and
    tomorrow. After-hours ends at 20:00 unless the calendar says otherwise (17:00 on half days).
    """
    t = pd.Timestamp(now).tz_convert(ET)
    today, clock = t.date(), t.time()
    if clock >= AFTER_END:
        return "overnight" if (today + timedelta(days=1)) in days else "closed"
    if today not in days:
        return "closed"
    opens, closes, *rest = days[today]
    after_end = rest[0] if rest else AFTER_END
    if clock < PRE_START:
        return "overnight"
    if clock < opens:
        return "pre"
    if clock < closes:
        return "regular"
    return "after" if clock < after_end else "closed"


def label(name: str) -> str:
    return LABELS.get(name, name)


def parse_calendar(rows) -> dict:
    """Alpaca /calendar rows (dicts or objects with date/open/close/session_close) -> {date: (open, close,
    after-hours end)}."""
    out = {}
    for r in rows or []:
        get = (lambda k: r.get(k)) if isinstance(r, dict) else (lambda k: getattr(r, k, None))
        d, o, c = get("date"), get("open"), get("close")
        if isinstance(d, str):
            d = date.fromisoformat(d[:10])
        elif isinstance(d, datetime):
            d = d.date()
        def to_t(v):
            if isinstance(v, dtime):
                return v
            if isinstance(v, datetime):
                return v.time()
            v = str(v).replace(":", "")[:4]  # "16:00" and "2000" both appear
            return dtime(int(v[:2]), int(v[2:]))
        if d and o and c:
            sc = get("session_close")
            out[d] = (to_t(o), to_t(c), to_t(sc) if sc else AFTER_END)
    return out


def calendar_window(now) -> tuple[str, str]:
    """(start, end) ISO dates for the calendar request: a few days back to a week ahead covers every session
    check, including long holiday weekends."""
    t = pd.Timestamp(now).tz_convert(ET).date()
    return (t - timedelta(days=4)).isoformat(), (t + timedelta(days=8)).isoformat()
