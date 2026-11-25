"""Minute-by-minute replay of the live momentum strategy (momentum.py) on historical SIP data.

Per trading day:
  1. Pre-filter from daily bars: stocks whose high reached the minimum gap vs the prior close,
     priced inside the price band, with enough dollar volume that day.
  2. Load their 1-minute bars (plus SPY for market context).
  3. Each minute inside the entry window, apply the filters (gap band, price band, cumulative
     dollar/share volume) and entry rules (above VWAP, near the day's high, optional opening-range
     breakout / market filter). Rank by gap, respect position/trade caps and no same-day re-entry.
  4. Fill at the next minute's open with the live marketable-limit cap (ask + buffer); skip if the
     price ran past the limit. Then manage the bracket: stop, target, breakeven, flatten time.

Several rule variants can be replayed in one pass over the data (`run_variants`), so they are
compared on exactly the same days and stocks.

Conservative choices: a stop and target hit inside the same minute counts as the stop; stops that
gap through fill at the bar's open; slippage and a half-spread are charged on every fill.
"""
from dataclasses import dataclass, field, replace
from datetime import date, time as dtime, timedelta

import numpy as np
import pandas as pd

import config
from research.data import HistoricalData


@dataclass
class Costs:
    half_spread: float = 0.0005  # paid on entry vs the last trade price
    slippage: float = 0.0005     # per fill, both sides


def _hhmm(s: str) -> dtime:
    h, m = s.split(":")
    return dtime(int(h), int(m))


@dataclass(frozen=True)
class Params:
    """Momentum rules. Defaults = what the live bot runs today (config.py)."""
    entry_start: str = field(default_factory=lambda: config.MOMENTUM_ENTRY_START)
    entry_end: str = field(default_factory=lambda: config.MOMENTUM_ENTRY_END)
    flatten_at: str = field(default_factory=lambda: config.MOMENTUM_FLATTEN_AT)
    min_gap: float = field(default_factory=lambda: config.MOMENTUM_MIN_GAP_PCT)
    max_gap: float = field(default_factory=lambda: config.MOMENTUM_MAX_GAP_PCT)
    pullback: float = field(default_factory=lambda: config.MOMENTUM_MAX_PULLBACK_FROM_HIGH_PCT)
    stop_mode: str = "pct"            # "pct" = fixed %, "atr" = multiple of the stock's daily ATR
    stop_pct: float = field(default_factory=lambda: config.MOMENTUM_STOP_PCT)
    stop_atr_mult: float = 0.6
    target_pct: float = field(default_factory=lambda: config.MOMENTUM_TAKE_PROFIT_PCT)
    target_r: float = 0.0             # >0: target = this many times the stop distance
    breakeven_pct: float = field(default_factory=lambda: config.MOMENTUM_BREAKEVEN_TRIGGER_PCT)
    breakeven_r: float = 0.0          # >0: breakeven trigger in stop-distance multiples
    orb_minutes: int = 0              # >0: require a break above the first N minutes' high
    spy_min: float | None = None      # skip entries while SPY's day change is below this


def stop_distance(p: Params, atr_pct: float) -> float:
    if p.stop_mode == "atr" and atr_pct == atr_pct and atr_pct > 0:
        return float(np.clip(p.stop_atr_mult * atr_pct, 0.01, 0.08))
    return p.stop_pct


def prepare_symbol_day(bars: pd.DataFrame) -> pd.DataFrame:
    """Add cumulative VWAP, volume, dollar volume and running high to one symbol's minute bars."""
    b = bars.sort_values("timestamp").reset_index(drop=True).copy()
    vw = b["vwap"].fillna(b["close"])
    b["cum_vol"] = b["volume"].cumsum()
    b["cum_dollar"] = (vw * b["volume"]).cumsum()
    b["vwap_cum"] = b["cum_dollar"] / b["cum_vol"].replace(0, np.nan)
    b["hod"] = b["high"].cummax()
    b["t"] = b["timestamp"].dt.time
    return b


def qualifies(row, prev_close: float, max_price: float, p: Params | None = None, or_high: float = 0.0,
              spy_change: float = 0.0) -> bool:
    """Same filters and entry confirmation as scanner.passes_filters + momentum.is_entry_setup,
    plus the optional variant rules (opening-range breakout, market filter)."""
    p = p or Params()
    price = row.close
    gap = price / prev_close - 1
    if not (p.min_gap <= gap <= p.max_gap and config.MOMENTUM_MIN_PRICE <= price <= max_price):
        return False
    if row.cum_dollar < config.MOMENTUM_MIN_DOLLAR_VOLUME or row.cum_vol < config.MOMENTUM_MIN_SHARE_VOLUME:
        return False
    if config.MOMENTUM_REQUIRE_ABOVE_VWAP and price < row.vwap_cum:
        return False
    if price < row.hod * (1 - p.pullback):
        return False
    if p.orb_minutes and price <= or_high:
        return False
    if p.spy_min is not None and spy_change == spy_change and spy_change < p.spy_min:
        return False
    return True


def simulate_exit(bars: pd.DataFrame, start_idx: int, fill: float, costs: Costs, p: Params | None = None,
                  atr_pct: float = float("nan")):
    """Walk the bracket from the fill bar. Returns (exit_price, exit_time, reason)."""
    p = p or Params()
    dist = stop_distance(p, atr_pct)
    stop = fill * (1 - dist)
    target = fill * (1 + (p.target_r * dist if p.target_r else p.target_pct))
    be_trigger = fill * (1 + (p.breakeven_r * dist if p.breakeven_r else p.breakeven_pct))
    flatten_at = _hhmm(p.flatten_at)
    breakeven = False
    for i in range(start_idx, len(bars)):
        bar = bars.iloc[i]
        if bar.t >= flatten_at:
            return bar.open * (1 - costs.slippage), bar.timestamp, "FLATTEN"
        if bar.low <= stop:  # stop first if both touched (conservative)
            px = min(bar.open, stop) if i > start_idx else stop
            return px * (1 - costs.slippage), bar.timestamp, "BREAKEVEN" if breakeven else "STOP"
        if bar.high >= target:
            return target, bar.timestamp, "TARGET"
        if not breakeven and bar.high >= be_trigger:
            breakeven, stop = True, max(stop, fill)  # takes effect from the next bar
    last = bars.iloc[-1]
    return last.close * (1 - costs.slippage), last.timestamp, "CLOSE"


def _simulate_day(day, p: Params, prepared, info, spy, max_price, costs) -> list:
    entry_start, entry_end = _hhmm(p.entry_start), _hhmm(p.entry_end)
    orb_end = (pd.Timestamp("2000-01-01 09:30") + pd.Timedelta(minutes=p.orb_minutes)).time()
    by_time = {}
    for sym, b in prepared.items():
        or_high = float(b.loc[b["t"] < orb_end, "high"].max()) if p.orb_minutes else 0.0
        start = max(entry_start, orb_end) if p.orb_minutes else entry_start
        for idx, row in enumerate(b.itertuples(index=False)):
            if start <= row.t < entry_end:
                by_time.setdefault(row.t, []).append((sym, idx, row, or_high))

    trades, open_until, traded, day_trades = [], [], set(), 0
    for t in sorted(by_time):
        now = by_time[t][0][2].timestamp
        open_until = [x for x in open_until if x > now]
        if day_trades >= config.MOMENTUM_MAX_TRADES_PER_DAY:
            break
        spy_change = spy.get(t, np.nan) / info["__spy_prev"] - 1
        cands = []
        for sym, idx, row, or_high in by_time[t]:
            if sym in traded:
                continue
            pc = info[sym]["prev_close"]
            if qualifies(row, pc, max_price, p, or_high, spy_change):
                cands.append((row.close / pc - 1, sym, idx, row))
        for gap, sym, idx, row in sorted(cands, key=lambda c: c[0], reverse=True):
            if len(open_until) >= config.MOMENTUM_MAX_POSITIONS or day_trades >= config.MOMENTUM_MAX_TRADES_PER_DAY:
                break
            bars = prepared[sym]
            if idx + 1 >= len(bars):
                continue
            nxt = bars.iloc[idx + 1]
            limit = row.close * (1 + costs.half_spread) * (1 + config.MOMENTUM_LIMIT_BUFFER_PCT)
            traded.add(sym)  # live bot also won't retry a symbol after an unfilled order
            minutes = (row.timestamp - row.timestamp.normalize()).seconds / 60 - 570
            if nxt.open > limit and nxt.low > limit:
                trades.append({"date": day, "symbol": sym, "filled": False, "entry_time": nxt.timestamp,
                               "gap": gap, "minutes": minutes})
                continue
            fill = min(nxt.open * (1 + costs.half_spread + costs.slippage), limit)
            atr_pct = info[sym]["atr_pct"]
            exit_px, exit_time, reason = simulate_exit(bars, idx + 1, fill, costs, p, atr_pct)
            adv = info[sym]["adv20"]
            trades.append({
                "date": day, "symbol": sym, "filled": True, "entry_time": nxt.timestamp, "exit_time": exit_time,
                "entry": fill, "exit": exit_px, "reason": reason, "ret": exit_px / fill - 1,
                "gap": gap, "minutes": minutes, "price": row.close, "vwap_dist": row.close / row.vwap_cum - 1,
                "rvol": row.cum_vol / adv if adv and adv > 0 else np.nan, "spy_change": spy_change,
                "stop_dist": stop_distance(p, atr_pct), "atr_pct": atr_pct,
            })
            open_until.append(exit_time)
            day_trades += 1
    return trades


def run_variants(variants: dict, days: int = 60, equity: float = 1000.0, costs: Costs | None = None,
                 universe=None, log=print, end: date | None = None, skip_days=()) -> dict:
    """Replay several rule variants over the same last `days` trading days up to `end` (default
    yesterday; today only once its data is final), leaving out `skip_days`.
    Returns {variant_name: trades DataFrame}."""
    costs = costs or Costs()
    data = HistoricalData(log=log)
    if universe is None:
        import scanner
        universe = scanner.MarketScanner(config.API_KEY, config.SECRET_KEY, config.DATA_API_KEY,
                                         config.DATA_SECRET_KEY, log=lambda m: None).refresh_universe(force=True)
    end = end or date.today() - timedelta(days=1)
    start = end - timedelta(days=int(days * 1.5) + 40)
    daily = data.daily(list(universe) + ["SPY"], start, end, tag=f"mom{len(universe)}")
    daily = daily.sort_values(["symbol", "date"])
    g = daily.groupby("symbol")
    daily["prev_close"] = g["close"].shift(1)
    daily["adv20"] = g["volume"].transform(lambda v: v.shift(1).rolling(20).mean())
    tr = pd.concat([daily["high"] - daily["low"], (daily["high"] - daily["prev_close"]).abs(),
                    (daily["low"] - daily["prev_close"]).abs()], axis=1).max(axis=1)
    daily["atr_pct"] = tr.groupby(daily["symbol"]).transform(lambda s: s.shift(1).rolling(14).mean()) / daily["prev_close"]
    trading_days = sorted(daily.loc[daily["symbol"] == "SPY", "date"].unique())[-days:]
    trading_days = [d for d in trading_days if d not in set(skip_days)]

    max_price = min(config.MOMENTUM_MAX_PRICE, equity * config.MOMENTUM_MAX_PRICE_EQUITY_PCT)
    min_gap = min(p.min_gap for p in variants.values())
    out = {name: [] for name in variants}
    for n, day in enumerate(trading_days, 1):
        d = daily[(daily["date"] == day) & daily["prev_close"].notna()]
        pre = d[(d["high"] / d["prev_close"] - 1 >= min_gap)
                & (d["low"] <= max_price) & (d["high"] >= config.MOMENTUM_MIN_PRICE)
                & (d["volume"] * d["vwap"].fillna(d["close"]) >= config.MOMENTUM_MIN_DOLLAR_VOLUME)
                & (d["symbol"] != "SPY")]
        if pre.empty:
            continue
        minute = data.minute_day(pre["symbol"].tolist() + ["SPY"], day)
        if minute.empty:
            continue
        info = pre.set_index("symbol")[["prev_close", "adv20", "atr_pct"]].to_dict("index")
        spy_prev = daily.loc[(daily["symbol"] == "SPY") & (daily["date"] == day), "prev_close"]
        info["__spy_prev"] = float(spy_prev.iloc[0]) if len(spy_prev) else np.nan
        spy_bars = minute[minute["symbol"] == "SPY"]
        spy = pd.Series(spy_bars["close"].values, index=spy_bars["timestamp"].dt.time)
        prepared = {s: prepare_symbol_day(gr) for s, gr in minute[minute["symbol"] != "SPY"].groupby("symbol")}
        for name, p in variants.items():
            out[name].extend(_simulate_day(day, p, prepared, info, spy, max_price, costs))
        if n % 20 == 0 or n == len(trading_days):
            log(f"  replayed {n}/{len(trading_days)} days")
    return {name: pd.DataFrame(rows) for name, rows in out.items()}


def run(days: int = 60, equity: float = 1000.0, costs: Costs | None = None, universe=None, log=print) -> pd.DataFrame:
    """Replay the live rules only."""
    return run_variants({"live": Params()}, days, equity, costs, universe, log)["live"]


__all__ = ["Costs", "Params", "replace", "run", "run_variants", "qualifies", "simulate_exit", "prepare_symbol_day"]
