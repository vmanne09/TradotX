"""Opening Range Breakout on "Stocks in Play", after Zarattini, Barbon & Aziz (2024),
"A Profitable Day Trading Strategy for the U.S. Equity Market" (Swiss Finance Institute RP 24-98).

Paper rules (as summarised in public write-ups), adapted to a $1,000 long-only account:
  - Universe: price >= $5, 20-day average volume >= 1M shares, 14-day ATR >= $0.50.
  - In play: relative volume of the first N minutes (vs. a normal day's pace) >= 1; rank by it.
  - Entry: long only if the opening-range candle closed up; buy on a break above its high.
  - Stop: entry minus a fraction of the daily ATR (paper: 10%). Exit at the close.
  - Our account takes the top `max_positions` (paper: 20) instead of all in-play names.

Look-ahead control: candidates are pre-selected only with information known at 09:30
(prior-day stats and the opening gap), never with the day's eventual volume or range.
"""
from dataclasses import dataclass
from datetime import date, time as dtime, timedelta

import numpy as np
import pandas as pd

import config
from research.data import HistoricalData
from research.momentum_replay import Costs

OPEN_SHARE_PER_MIN = 0.012  # a normal day's share of daily volume per minute in the first minutes


@dataclass(frozen=True)
class OrbParams:
    range_minutes: int = 5
    stop_atr_frac: float = 0.10
    rv_min: float = 1.0
    max_positions: int = 4
    exit_at: str = "15:55"
    min_price: float = 5.0
    min_adv: float = 1_000_000
    min_atr: float = 0.50
    prefilter_gap: float = 0.02   # |open gap| known at 09:30, keeps data volume manageable
    prefilter_top: int = 60


def _t(s):
    h, m = s.split(":")
    return dtime(int(h), int(m))


def simulate_symbol(bars: pd.DataFrame, p: OrbParams, atr: float, costs: Costs):
    """bars: one stock's regular-session minute bars. Returns a trade dict or None."""
    orb_end = (pd.Timestamp("2000-01-01 09:30") + pd.Timedelta(minutes=p.range_minutes)).time()
    opening = bars[bars["t"] < orb_end]
    rest = bars[bars["t"] >= orb_end].reset_index(drop=True)
    if len(opening) < max(2, p.range_minutes - 1) or rest.empty:
        return None
    o_open, o_close, o_high = opening["open"].iloc[0], opening["close"].iloc[-1], opening["high"].max()
    if o_close <= o_open:
        return None  # long only: the opening candle must be up
    exit_t = _t(p.exit_at)
    entry_i = None
    for i, bar in enumerate(rest.itertuples(index=False)):
        if bar.t >= exit_t:
            return None
        if bar.high > o_high:
            entry_i = i
            break
    if entry_i is None:
        return None
    bar = rest.iloc[entry_i]
    fill = max(bar.open, o_high) * (1 + costs.half_spread + costs.slippage)  # buy-stop fills at the break
    stop = fill - p.stop_atr_frac * atr
    for j in range(entry_i, len(rest)):
        b = rest.iloc[j]
        if b.t >= exit_t:
            return dict(entry=fill, exit=b.open * (1 - costs.slippage), reason="CLOSE", entry_time=bar.timestamp,
                        exit_time=b.timestamp)
        if b.low <= stop:
            px = min(b.open, stop) if j > entry_i else stop
            return dict(entry=fill, exit=px * (1 - costs.slippage), reason="STOP", entry_time=bar.timestamp,
                        exit_time=b.timestamp)
    last = rest.iloc[-1]
    return dict(entry=fill, exit=last.close * (1 - costs.slippage), reason="CLOSE", entry_time=bar.timestamp,
                exit_time=last.timestamp)


def run_variants(variants: dict, days: int = 120, costs: Costs | None = None, log=print) -> dict:
    costs = costs or Costs()
    data = HistoricalData(log=log)
    import scanner
    universe = scanner.MarketScanner(config.API_KEY, config.SECRET_KEY, config.DATA_API_KEY,
                                     config.DATA_SECRET_KEY, log=lambda m: None).refresh_universe(force=True)
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=int(days * 1.5) + 40)
    daily = data.daily(list(universe) + ["SPY"], start, end, tag=f"mom{len(universe)}").sort_values(["symbol", "date"])
    g = daily.groupby("symbol")
    daily["prev_close"] = g["close"].shift(1)
    daily["adv20"] = g["volume"].transform(lambda v: v.shift(1).rolling(20).mean())
    tr = pd.concat([daily["high"] - daily["low"], (daily["high"] - daily["prev_close"]).abs(),
                    (daily["low"] - daily["prev_close"]).abs()], axis=1).max(axis=1)
    daily["atr14"] = tr.groupby(daily["symbol"]).transform(lambda s: s.shift(1).rolling(14).mean())
    trading_days = sorted(daily.loc[daily["symbol"] == "SPY", "date"].unique())[-days:]
    base = min(variants.values(), key=lambda p: p.prefilter_gap)

    out = {k: [] for k in variants}
    for n, day in enumerate(trading_days, 1):
        d = daily[(daily["date"] == day) & daily["prev_close"].notna() & (daily["symbol"] != "SPY")].copy()
        d["gap_open"] = d["open"] / d["prev_close"] - 1
        pre = d[(d["prev_close"] >= base.min_price) & (d["adv20"] >= base.min_adv) & (d["atr14"] >= base.min_atr)
                & (d["gap_open"].abs() >= base.prefilter_gap)]
        pre = pre.reindex(pre["gap_open"].abs().sort_values(ascending=False).index).head(base.prefilter_top)
        if pre.empty:
            continue
        minute = data.minute_day(pre["symbol"].tolist(), day)
        if minute.empty:
            continue
        minute = minute.assign(t=minute["timestamp"].dt.time)
        info = pre.set_index("symbol")[["adv20", "atr14", "gap_open"]].to_dict("index")
        groups = dict(tuple(minute.groupby("symbol")))
        for name, p in variants.items():
            orb_end = (pd.Timestamp("2000-01-01 09:30") + pd.Timedelta(minutes=p.range_minutes)).time()
            ranked = []
            for sym, bars in groups.items():
                vol = bars.loc[bars["t"] < orb_end, "volume"].sum()
                rv = vol / (info[sym]["adv20"] * OPEN_SHARE_PER_MIN * p.range_minutes)
                if rv >= p.rv_min:
                    ranked.append((rv, sym))
            for rv, sym in sorted(ranked, reverse=True)[: p.max_positions]:
                tr_ = simulate_symbol(groups[sym].sort_values("timestamp").reset_index(drop=True), p,
                                      info[sym]["atr14"], costs)
                if tr_:
                    out[name].append({"date": day, "symbol": sym, "filled": True, "rv": rv,
                                      "gap": info[sym]["gap_open"], "ret": tr_["exit"] / tr_["entry"] - 1,
                                      "stop_pct": p.stop_atr_frac * info[sym]["atr14"] / tr_["entry"], **tr_})
        if n % 20 == 0 or n == len(trading_days):
            log(f"  ORB replayed {n}/{len(trading_days)} days")
    return {k: pd.DataFrame(v) for k, v in out.items()}
