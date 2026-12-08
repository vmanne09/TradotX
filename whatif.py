"""What-if planner math: dollar outcomes of buy and sell scenarios, and how often a stock's own past price
action reached each level.

Every past session is a starting point. From its close, the next `horizon` sessions' highs and lows say whether a
price level `x%` away was reached, and which of a target and a stop was reached first. Daily bars can't show the
order inside one day, so a day that touches both counts as the stop first (the cautious reading). A day that opens
past a level fills at the open: a gap down through a stop sells below it, a gap up through a target sells above it.

These are historical frequencies for this one stock, not predictions.
"""
import numpy as np
import pandas as pd

HORIZONS = {"1 week": 5, "2 weeks": 10, "1 month": 21}
MIN_STARTS = 120  # fewer usable start days than this and the odds are too thin to show


def _windows(bars: pd.DataFrame, horizon: int):
    """(open, high, low, close) of the next `horizon` sessions after each start day, each divided by that
    start day's close: arrays of shape (starts, horizon). Start days without a full window are left out."""
    c = bars["close"].to_numpy(float)
    n = len(c) - horizon
    if n <= 0:
        return None
    idx = np.arange(n)[:, None] + np.arange(1, horizon + 1)[None, :]
    base = c[:n, None]
    return tuple(bars[k].to_numpy(float)[idx] / base for k in ("open", "high", "low", "close"))


def enough(bars: pd.DataFrame | None, horizon: int) -> bool:
    return bars is not None and len(bars) - horizon >= MIN_STARTS


def touch_odds(bars: pd.DataFrame, ratio: float, horizon: int) -> float | None:
    """Share of past start days on which price reached `ratio` x the start close within `horizon` sessions
    (at or above it for ratio >= 1, at or below it for ratio < 1)."""
    w = _windows(bars, horizon)
    if w is None:
        return None
    _, hi, lo, _ = w
    hit = hi.max(axis=1) >= ratio if ratio >= 1 else lo.min(axis=1) <= ratio
    return float(hit.mean())


def race(bars: pd.DataFrame, up: float, down: float, horizon: int) -> dict | None:
    """Target (`up` x price) against stop (`down` x price) over `horizon` sessions, from every past start day.

    Returns the share of starts where the target came first, the stop came first, or neither within the
    horizon, plus the average exit ratio in each case (fill price / start price) and overall.
    """
    w = _windows(bars, horizon)
    if w is None:
        return None
    op, hi, lo, cl = w
    never = horizon + 1
    t_day = np.where((hi >= up).any(axis=1), (hi >= up).argmax(axis=1), never)
    s_day = np.where((lo <= down).any(axis=1), (lo <= down).argmax(axis=1), never)
    rows = np.arange(len(op))
    stop_first = (s_day <= t_day) & (s_day < never)  # same day: cautious, stop first
    target_first = (t_day < s_day) & (t_day < never)
    neither = ~stop_first & ~target_first
    exit_ratio = np.empty(len(op))
    sd, td = np.minimum(s_day, horizon - 1), np.minimum(t_day, horizon - 1)
    exit_ratio[stop_first] = np.minimum(op[rows, sd], down)[stop_first]      # gap down sells at the open
    exit_ratio[target_first] = np.maximum(op[rows, td], up)[target_first]    # gap up sells at the open
    exit_ratio[neither] = cl[:, -1][neither]                                 # still held: last close
    pick = lambda m: float(exit_ratio[m].mean()) if m.any() else None
    return {"target": float(target_first.mean()), "stop": float(stop_first.mean()), "neither": float(neither.mean()),
            "exit_target": pick(target_first), "exit_stop": pick(stop_first), "exit_neither": pick(neither),
            "avg_exit": float(exit_ratio.mean()), "starts": len(op),
            "days_target": float(t_day[target_first].mean() + 1) if target_first.any() else None,
            "days_stop": float(s_day[stop_first].mean() + 1) if stop_first.any() else None}


def close_range(bars: pd.DataFrame, horizon: int) -> dict | None:
    """Where the price closed `horizon` sessions later, as ratios of the start close: 10th/50th/90th percentile."""
    w = _windows(bars, horizon)
    if w is None:
        return None
    last = w[3][:, -1]
    lo, mid, hi = np.percentile(last, [10, 50, 90])
    return {"low": float(lo), "mid": float(mid), "high": float(hi), "up": float((last > 1).mean())}


def pnl(shares: float, cost: float, price: float) -> tuple[float, float]:
    """($ gain, % gain) on `shares` bought at `cost` if sold at `price`."""
    if not shares or not cost:
        return 0.0, 0.0
    return shares * (price - cost), price / cost - 1


def average_in(shares: float, cost: float, add_shares: float, add_price: float) -> tuple[float, float]:
    """(total shares, new average cost) after buying `add_shares` more at `add_price`."""
    total = shares + add_shares
    if total <= 0:
        return 0.0, 0.0
    return total, (shares * cost + add_shares * add_price) / total


def ladder(bars: pd.DataFrame, price: float, shares: float, cost: float, horizon: int, levels: dict) -> pd.DataFrame:
    """One row per named price level: P&L on the position if sold there and how often price reached it."""
    rows = []
    for name, lvl in levels.items():
        if not lvl or lvl <= 0:
            continue
        usd, pct = pnl(shares, cost, lvl)
        odds = None if abs(lvl / price - 1) < 1e-9 else touch_odds(bars, lvl / price, horizon)
        rows.append({"Scenario": name, "Price": lvl, "Move %": (lvl / price - 1) * 100,
                     "P&L $": usd, "P&L %": pct * 100, "Reached %": float("nan") if odds is None else odds * 100})
    return pd.DataFrame(rows).sort_values("Price", ascending=False).reset_index(drop=True)
