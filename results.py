"""Closed-trade results per strategy, each trade compared with SPY over the same dates.

Alpaca's filled orders are the source of truth: they include exits that happened on Alpaca's servers
(bracket stops and targets), which the bot's own tables never see. Buys and sells are matched first-in,
first-out per symbol into round trips, then tagged with the strategy that opened them.
"""
import pandas as pd

ET = "America/New_York"
STRATEGIES = ["Steady Uptrend", "Reversal (Q1)", "Swing", "Momentum", "Probe · Swing", "Probe · Momentum", "Crypto"]


def orders_frame(orders: list[dict]) -> pd.DataFrame:
    """Filled (or partly filled) orders from Alpaca's raw /orders payload."""
    out = []
    for o in orders or []:
        qty = float(o.get("filled_qty") or 0)
        px = float(o.get("filled_avg_price") or 0)
        if qty <= 0 or px <= 0 or not o.get("filled_at"):
            continue
        out.append({"id": o.get("id"), "symbol": o["symbol"], "side": str(o.get("side", "")).lower(), "qty": qty,
                    "price": px, "time": pd.Timestamp(o["filled_at"]).tz_convert(ET),
                    "crypto": o.get("asset_class") == "crypto" or "/" in o["symbol"]})
    return pd.DataFrame(out, columns=["id", "symbol", "side", "qty", "price", "time", "crypto"])


def round_trips(orders: pd.DataFrame) -> pd.DataFrame:
    """FIFO-match buys to later sells per symbol. One row per (buy, sell) pairing; sells with no prior
    buy in the window (positions opened earlier, or shorts) are skipped."""
    cols = ["symbol", "crypto", "entry_time", "exit_time", "qty", "entry", "exit", "pnl", "ret"]
    trips = []
    for sym, g in orders.sort_values("time").groupby("symbol"):
        lots = []  # [remaining qty, price, time]
        for o in g.itertuples(index=False):
            if o.side == "buy":
                lots.append([o.qty, o.price, o.time])
                continue
            left = o.qty
            while left > 1e-9 and lots:
                take = min(left, lots[0][0])
                entry, t0 = lots[0][1], lots[0][2]
                trips.append({"symbol": sym, "crypto": bool(o.crypto), "entry_time": t0, "exit_time": o.time,
                              "qty": take, "entry": entry, "exit": o.price, "pnl": (o.price - entry) * take,
                              "ret": o.price / entry - 1})
                lots[0][0] -= take
                left -= take
                if lots[0][0] <= 1e-9:
                    lots.pop(0)
    return pd.DataFrame(trips, columns=cols)


def label(trips: pd.DataFrame, uptrend_rows: list[dict], momentum_rows: list[dict],
          probe_rows: list[dict] | None = None, reversal_rows: list[dict] | None = None) -> pd.DataFrame:
    """Strategy that opened each trip: crypto by asset; probes, Uptrend, Momentum by (symbol, entry day);
    else Swing."""
    probe = {(r["symbol"], r.get("entry_date")): r.get("strategy") for r in probe_rows or []}
    up = {(r["symbol"], r.get("entry_date")) for r in uptrend_rows}
    rev = {(r["symbol"], r.get("entry_date")) for r in reversal_rows or []}
    mom = {(r["symbol"], r.get("trade_date")) for r in momentum_rows}
    t = trips.copy()

    def which(r):
        day = r.entry_time.date().isoformat()
        if r.crypto:
            return "Crypto"
        if (r.symbol, day) in probe:
            return "Probe · Momentum" if probe[(r.symbol, day)] == "momentum" else "Probe · Swing"
        if (r.symbol, day) in up:
            return "Steady Uptrend"
        if (r.symbol, day) in rev:
            return "Reversal (Q1)"
        if (r.symbol, day) in mom:
            return "Momentum"
        return "Swing"

    t["strategy"] = [which(r) for r in t.itertuples(index=False)] if len(t) else pd.Series(dtype=str)
    return t


def add_spy(trips: pd.DataFrame, spy_close: pd.Series) -> pd.DataFrame:
    """SPY's close-to-close change from each trip's entry day to its exit day (0 for same-day trades)."""
    t = trips.copy()
    if t.empty or spy_close.empty:
        t["spy_ret"] = float("nan")
        return t
    c = spy_close.sort_index()
    c.index = pd.to_datetime(c.index).date

    def close_on(d):
        s = c[c.index <= d]
        return float(s.iloc[-1]) if len(s) else float("nan")

    t["spy_ret"] = [close_on(y.date()) / close_on(x.date()) - 1 for x, y in zip(t["entry_time"], t["exit_time"])]
    return t


def scorecard(trips: pd.DataFrame) -> pd.DataFrame:
    """Per strategy plus 'All': trades, win rate, average return vs SPY over the same dates, total P&L."""
    rows = []
    groups = [(s, trips[trips["strategy"] == s]) for s in STRATEGIES] + [("All strategies", trips)]
    for name, g in groups:
        if g.empty:
            continue
        w = g["qty"] * g["entry"]  # weight by dollars invested so a $5 sliver doesn't count like $200
        avg = float((g["ret"] * w).sum() / w.sum())
        spy = g["spy_ret"]
        avg_spy = float((spy * w).sum() / w[spy.notna()].sum()) if spy.notna().any() else float("nan")
        rows.append({"Strategy": name, "Trades": len(g), "Win rate": float((g["pnl"] > 0).mean()),
                     "Avg return": avg, "SPY same dates": avg_spy, "Edge vs SPY": avg - avg_spy,
                     "Total P&L": float(g["pnl"].sum()), "Best": float(g["ret"].max()), "Worst": float(g["ret"].min())})
    return pd.DataFrame(rows)
