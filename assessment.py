"""Single-ticker assessment: this week's trend and the swing bot's own buy-in / sell-out levels.

Everything here is the bot's rule set applied to one symbol (RSI/RVOL/EMA regime, ATR brackets),
not a forecast. Pure functions over daily bars so it can be tested without the network.
"""
import math

import pandas as pd

import config
import indicators

MIN_BARS = 60  # EMA50 + a few weeks of history


def _pct(a: float, b: float) -> float:
    return a / b - 1 if b else 0.0


def assess(bars: pd.DataFrame, market_stressed: bool = False, position_usd: float | None = None) -> dict:
    """bars: daily OHLCV, oldest first. Returns a dict for the Ticker Lookup tab."""
    if bars is None or len(bars) < MIN_BARS:
        return {"ok": False, "reason": f"Need at least {MIN_BARS} daily bars of history."}
    df = indicators.calculate_technical_indicators(bars[["open", "high", "low", "close", "volume"]].copy())
    last = df.iloc[-1]
    close, atr = float(last["close"]), float(last["atr"])
    ema20, ema50 = float(last["ema20"]), float(last["ema50"])
    rsi, rvol = float(last["rsi"]), float(last["rvol"])
    rsi_delta = float(last.get("rsi_delta", 0.0) or 0.0)
    regime = indicators.detect_market_regime(df)

    # ---- this week's trend ----
    week_change = _pct(close, float(df["close"].iloc[-6]))
    month_change = _pct(close, float(df["close"].iloc[-22]))
    ema20_slope = _pct(ema20, float(df["ema20"].iloc[-6]))
    if regime == "bull" and ema20_slope > 0:
        trend = "Uptrend"
    elif regime == "bear" and ema20_slope < 0:
        trend = "Downtrend"
    else:
        trend = "Sideways"
    week_move = atr * math.sqrt(5)  # typical one-week move if daily ranges stay as they are
    week_low = df["low"].iloc[-5:].min()
    week_high = df["high"].iloc[-5:].max()

    # ---- the bot's own rules ----
    th = indicators._regime_thresholds(regime)
    checks = [
        ("RSI in buy band", th["entry_rsi_min"] <= rsi <= th["entry_rsi_max"],
         f"RSI {rsi:.1f}, band {th['entry_rsi_min']:.0f}-{th['entry_rsi_max']:.0f}"),
        ("Volume participation", rvol >= th["entry_rvol_min"], f"RVOL {rvol:.2f}, need {th['entry_rvol_min']:.2f}+"),
    ]
    if config.REQUIRE_RSI_RECOVERY:
        checks.append(("RSI turning up", rsi_delta >= config.RSI_RECOVERY_DELTA_MIN, f"RSI change {rsi_delta:+.1f} today"))
    if config.REQUIRE_UPTREND:
        checks.append(("Uptrend", close >= ema50 and ema20 >= ema50, "price and EMA20 above EMA50"))
    entry_ok = indicators.is_high_probability_setup(df, regime)
    exit_ok = indicators.is_exit_setup(df, regime)

    if entry_ok and market_stressed:
        status, tone = "Setup met, but new entries are paused (market stress)", "warn"
    elif entry_ok:
        status, tone = "The bot would buy at the next cycle", "good"
    elif exit_ok:
        status, tone = "Exit signal: the bot would sell an open position", "bad"
    else:
        status, tone = "No setup yet: the bot is waiting", "neutral"

    # ---- levels ----
    # Buy-in zone: a pullback toward EMA20, never more than 1 ATR under the price. Above it, the bot
    # is chasing; below EMA20 it waits for the price to reclaim it.
    if close >= ema20:
        zone_low, zone_high = max(ema20, close - atr), close
        zone_note = "Pullback toward the 20-day average"
    else:
        zone_low, zone_high = ema20, ema20 + 0.25 * atr
        zone_note = "Wait for the price to reclaim the 20-day average"
    entry_ref = (zone_low + zone_high) / 2
    stop = entry_ref - config.STOP_LOSS_ATR_MULTIPLIER * atr
    target = entry_ref + config.TAKE_PROFIT_ATR_MULTIPLIER * atr
    pos = position_usd if position_usd is not None else config.BASE_CAPITAL * 0.25
    shares = pos / entry_ref if entry_ref else 0.0

    return {
        "ok": True,
        "close": close, "as_of": df.index[-1],
        "trend": trend, "regime": regime,
        "week_change": week_change, "month_change": month_change, "ema20_slope": ema20_slope,
        "week_low": float(week_low), "week_high": float(week_high),
        "range_low": close - week_move, "range_high": close + week_move,
        "rsi": rsi, "rvol": rvol, "atr": atr, "atr_pct": atr / close if close else 0.0,
        "ema20": ema20, "ema50": ema50,
        "status": status, "tone": tone, "entry_ok": entry_ok, "exit_ok": exit_ok, "checks": checks,
        "zone_low": zone_low, "zone_high": zone_high, "zone_note": zone_note, "entry_ref": entry_ref,
        "stop": stop, "target": target,
        "risk_pct": _pct(stop, entry_ref), "reward_pct": _pct(target, entry_ref),
        "reward_risk": config.TAKE_PROFIT_ATR_MULTIPLIER / config.STOP_LOSS_ATR_MULTIPLIER,
        "position_usd": pos, "risk_usd": shares * (stop - entry_ref), "reward_usd": shares * (target - entry_ref),
        "exit_rsi": th["exit_rsi_min"],
        "chart": df[["close", "ema20", "ema50"]].iloc[-90:],
    }


# ---------------------------------------------------------------------------------------------
# Forward odds: how often this stock went up over the next 1 week / 2 weeks / 1 month, historically,
# on days that looked like today (same trend regime and RSI zone). Shrunk toward the stock's overall
# rate when there are few similar days, so thin samples can't produce confident-looking numbers.
# ---------------------------------------------------------------------------------------------
HORIZONS = {"1 week": 5, "2 weeks": 10, "1 month": 21}
SHRINK_K = 60          # pseudo-days of the stock's overall behaviour mixed into the similar-day estimate
MIN_HISTORY = 250      # about a year of daily bars


def _state(df: pd.DataFrame) -> pd.DataFrame:
    close, e20, e50 = df["close"], df["ema20"], df["ema50"]
    regime = pd.Series("chop", index=df.index)
    regime[(close >= e50) & (e20 >= e50)] = "bull"
    regime[(close <= e50) & (e20 <= e50)] = "bear"
    rsi_zone = pd.cut(df["rsi"], [-1, 40, 60, 101], labels=["low", "mid", "high"]).astype(str)
    return pd.DataFrame({"regime": regime, "rsi_zone": rsi_zone})


def forward_odds(bars: pd.DataFrame, position_usd: float | None = None) -> dict:
    """bars: split-adjusted daily OHLCV, oldest first (ideally several years)."""
    if bars is None or len(bars) < MIN_HISTORY:
        return {"ok": False, "reason": f"Need about a year of daily history ({MIN_HISTORY} bars)."}
    df = indicators.calculate_technical_indicators(bars[["open", "high", "low", "close", "volume"]].copy())
    df = df.iloc[50:]  # let EMA50 settle
    st = _state(df)
    today = st.iloc[-1]
    similar = (st["regime"] == today["regime"]) & (st["rsi_zone"] == today["rsi_zone"])
    close = float(df["close"].iloc[-1])
    pos = position_usd if position_usd is not None else config.BASE_CAPITAL * 0.25
    out = {"ok": True, "regime": today["regime"], "rsi_zone": today["rsi_zone"], "close": close,
           "years": len(df) / 252, "horizons": []}
    for label, h in HORIZONS.items():
        fwd = df["close"].shift(-h) / df["close"] - 1
        valid = fwd.notna()
        all_r, sim_r = fwd[valid], fwd[valid & similar]
        n = len(sim_r)
        w = n / (n + SHRINK_K)
        p_all = float((all_r > 0).mean())
        p_up = w * float((sim_r > 0).mean()) + (1 - w) * p_all if n else p_all
        med = w * float(sim_r.median()) + (1 - w) * float(all_r.median()) if n else float(all_r.median())
        pool = sim_r if n >= 30 else all_r
        lo, hi = float(pool.quantile(0.1)), float(pool.quantile(0.9))
        out["horizons"].append({
            "label": label, "days": h, "p_up": p_up, "p_down": 1 - p_up, "p_up_overall": p_all,
            "bullish": p_up >= 0.5, "median_ret": med,
            "usd_per_share": med * close, "usd_position": med * pos,
            "price_lo": close * (1 + lo), "price_hi": close * (1 + hi),
            "similar_days": n, "independent": max(1, n // h),  # overlapping windows: ~n/h independent samples
        })
    return out
