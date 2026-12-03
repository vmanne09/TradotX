"""This week's watchlist: the ~800 most traded US stocks, each with its odds of rising and the bot's buy plan.

Built every weekday evening right after the Top-10 lists, from the same cached 5-year daily prices (so it costs no
extra downloads). For each stock:
  * odds of being higher after 1 week, 2 weeks and 1 month on past days that looked like today
    (assessment.forward_odds, the same model as the Ticker Lookup cards), with the stock's normal rate alongside;
  * what the bot would do (buy / waiting / sell signal / paused), its 4 checks, and the buy zone, target, stop and
    reward : risk (assessment.assess).
At the 9:45 ET morning snapshot the shortlist (best odds, plus every stock at most one check from a buy) is
re-assessed with live prices, so "Bot would buy" reflects how the day has opened. Odds stay from the evening
build: they describe days like yesterday's close and barely move intraday.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

import assessment
import config

PATH = Path(__file__).resolve().parent / "models" / "weekly_watchlist.json"
HORIZONS = ("1 week", "2 weeks", "1 month")
MIN_SIMILAR = 150   # matching past days required to rank a stock; fewer is too thin to trust
MIN_VOL = 0.15      # annualised volatility floor (matches research.top_odds.MIN_VOL)
NEAR_LIVE = 40      # near misses re-checked live at 9:45, best 1-week odds first
TOP_N = 20          # rows shown per horizon
STATUS = {"good": "Would buy", "warn": "Paused", "bad": "Sell signal", "neutral": "Waiting"}


def _row(sym: str, bars: pd.DataFrame, stressed: bool) -> dict | None:
    # Skip near-cash instruments (Treasury-bill funds, stocks pinned by a pending buyout): they edge up almost
    # every week, so their "odds" are near 100% and mean nothing. Same floor as the Top-10 lists.
    vol = float(bars["close"].pct_change().tail(252).std() * (252 ** 0.5))
    if not vol or vol < MIN_VOL:
        return None
    o = assessment.forward_odds(bars)
    if not o.get("ok"):
        return None
    a = assessment.assess(bars.tail(260), market_stressed=stressed)
    if not a.get("ok"):
        return None
    checks = [(n, bool(ok)) for n, ok, _ in a["checks"]]
    return {
        "symbol": sym, "price": float(a["close"]), "tone": a["tone"], "status": STATUS.get(a["tone"], "Waiting"),
        "passed": sum(ok for _, ok in checks), "n_checks": len(checks),
        "missing": [n for n, ok in checks if not ok],
        "zone_low": float(a["zone_low"]), "zone_high": float(a["zone_high"]), "target": float(a["target"]),
        "stop": float(a["stop"]), "rr": float(a["reward_risk"]),
        "odds": {h["label"]: {"p_up": h["p_up"], "p_all": h["p_up_overall"], "similar": h["similar_days"],
                              "independent": h["independent"], "usd_position": h["usd_position"],
                              "median_ret": h["median_ret"]} for h in o["horizons"]},
        "live": False,
    }


def build(log=print) -> dict:
    """Score the Top-10 universe (evening job). Reuses the 5-year price cache the Top-10 run just filled."""
    import lookup_engine
    from research import top_odds
    from research.data import HistoricalData
    data = HistoricalData(log=log)
    p = top_odds.PROFILES["steady"]
    bars = top_odds.load_bars(data, top_odds.universe(data, p, log), p.cache_tag)
    end = top_odds.last_complete_day()
    spy = data.daily(["SPY"], end - timedelta(days=400), end, tag="spywl")
    spy = spy.set_index("timestamp").sort_index()
    now = datetime.now(timezone.utc)
    stressed = lookup_engine.stressed(spy, now) if not spy.empty else False
    rows = []
    for sym, b in bars.groupby("symbol"):
        b = b.sort_values("timestamp").set_index("timestamp")
        try:
            r = _row(sym, b, stressed)
        except Exception:
            r = None
        if r:
            rows.append(r)
    model = {"generated": now.isoformat(timespec="minutes"), "as_of": str(bars["timestamp"].max())[:10],
             "universe": int(bars["symbol"].nunique()), "market_stressed": bool(stressed), "live_at": None,
             "rows": rows}
    PATH.parent.mkdir(exist_ok=True)
    PATH.write_text(json.dumps(model, default=float), encoding="utf-8")
    log(f"Weekly watchlist built: {len(rows)} stocks scored")
    return model


def load() -> dict | None:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def ranked(model: dict, horizon: str, mode: str = "odds", top: int = TOP_N) -> list[dict]:
    """Rows for one horizon. mode 'odds': best chance of rising first, among stocks with enough history.
    mode 'buy': stocks the bot would buy (or would, if not paused), best odds first."""
    rows = [r for r in (model or {}).get("rows", []) if horizon in r.get("odds", {})]
    if mode == "buy":
        rows = [r for r in rows if r["tone"] in ("good", "warn")]
    else:
        rows = [r for r in rows if r["odds"][horizon]["similar"] >= MIN_SIMILAR]
    rows.sort(key=lambda r: (-r["odds"][horizon]["p_up"], -(r["odds"][horizon]["p_up"] - r["odds"][horizon]["p_all"])))
    return rows[:top] if top else rows


def shortlist(model: dict) -> list[str]:
    """Symbols worth a live re-check at 9:45: the top of each horizon plus anything within one check of a buy."""
    rows = model.get("rows", [])
    syms = {r["symbol"] for h in HORIZONS for r in ranked(model, h)}
    syms |= {r["symbol"] for r in rows if r["tone"] in ("good", "warn")}
    near = [r for r in rows if r["passed"] == r["n_checks"] - 1 and "1 week" in r["odds"]]
    near.sort(key=lambda r: -r["odds"]["1 week"]["p_up"])
    syms |= {r["symbol"] for r in near[:NEAR_LIVE]}
    return sorted(syms)


def refresh_live(client, next_open=None, now: datetime | None = None, log=print) -> int:
    """Morning snapshot: re-assess the shortlist with live prices. Returns how many rows were refreshed."""
    import lookup_engine
    model = load()
    if not model or not model.get("rows"):
        return 0
    now = now or datetime.now(timezone.utc)
    syms = shortlist(model)
    hist = {}
    for i in range(0, len(syms), 100):
        hist.update(lookup_engine.daily_history(client, syms[i:i + 100] + ["SPY"], now))
    try:
        for i in range(0, len(syms), 100):
            part = {s: hist[s] for s in syms[i:i + 100] + ["SPY"] if s in hist}
            live, _ = lookup_engine.live_today(client, list(part), part, now)
            hist.update(live)
    except Exception as exc:
        log(f"Weekly watchlist: live prices unavailable, using 16-minute-old bars ({exc})")
    stressed = lookup_engine.stressed(hist.get("SPY"), now)
    by_sym = {r["symbol"]: r for r in model["rows"]}
    done = 0
    for s in syms:
        if s not in hist or s not in by_sym:
            continue
        a = assessment.assess(hist[s], market_stressed=stressed)
        if not a.get("ok"):
            continue
        checks = [(n, bool(ok)) for n, ok, _ in a["checks"]]
        by_sym[s].update({"price": float(a["close"]), "tone": a["tone"], "status": STATUS.get(a["tone"], "Waiting"),
                          "passed": sum(ok for _, ok in checks), "n_checks": len(checks),
                          "missing": [n for n, ok in checks if not ok], "zone_low": float(a["zone_low"]),
                          "zone_high": float(a["zone_high"]), "target": float(a["target"]),
                          "stop": float(a["stop"]), "rr": float(a["reward_risk"]), "live": True})
        done += 1
    model["live_at"] = now.isoformat(timespec="minutes")
    model["market_stressed"] = bool(stressed)
    PATH.write_text(json.dumps(model, default=float), encoding="utf-8")
    log(f"Weekly watchlist: {done} of {len(syms)} shortlisted stocks re-assessed with live prices")
    return done


def position_usd() -> float:
    return config.BASE_CAPITAL * 0.25
