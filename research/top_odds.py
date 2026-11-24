"""Top 10 tickers most likely to go up: ranked by a method that was tested before it was trusted.

    python -m research.top_odds            # both lists
    python -m research.top_odds steady     # Steady Uptrend list  -> models/top_odds.json
    python -m research.top_odds under5     # Under $5 Uptrend     -> models/top_odds_under5.json

Why it is built this way
- Ranking thousands of stocks by their own past "% of weeks up" mostly finds lucky noise: the best of
  many noisy estimates is biased upward. So each method below is judged on what its top-10 picks did
  *afterwards*, walking forward through history, against the average stock in the same list.
- Methods are fixed in advance (no tuning). One is chosen on the older 60% of dates and judged on the
  newest 40% it never saw. The probabilities shown in the dashboard are those holdout hit rates.
- Survivorship bias (today's listed stocks only) flatters everything, most of all for cheap stocks,
  which are delisted far more often. Results are shown relative to the average stock in the same list.

Lists (profiles)
- Steady Uptrend: the ~800 most liquid US common stocks priced $10+. Cost 0.10% round trip.
- Under $5 Uptrend: on each historical date, only stocks that traded between $1 and $5 that day with
  $1M+ median daily dollar volume (no hindsight about which ones later rose). Cost 0.50% round trip
  (wide spreads). Huge one-day moves are normal here, so the bad-print filter is looser.

Methods (higher score = buy candidate), all using only prices known at the close of the ranking day:
  M1 Steady uptrend   P(up) = Phi(mu*sqrt(h)/sigma): 12-1 month drift (shrunk halfway to the cross-section)
                      over 60-day volatility. Favors stocks that rise steadily with small swings.
  M2 12-1 momentum    Jegadeesh & Titman (1993): best return from 12 months to 1 month ago.
  M3 Low-vol uptrend  Lowest 60-day volatility among stocks above their 200-day average.
  M4 Dip in uptrend   Short-term reversal (Jegadeesh 1990; Lehmann 1990) only inside long-term uptrends:
                      worst 1-month return among stocks above the 200-day average with positive 12-1.
  M5 Steady + dip     M1 score, restricted to stocks whose 1-month return is in the bottom half.
"""
import json
import math
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

import config
from research.data import HistoricalData

MODELS = Path(__file__).resolve().parent.parent / "models"
HORIZONS = {"1 week": 5, "2 weeks": 10, "1 month": 21}
TOP_N = 10
YEARS = 5
SELECTION_SHARE = 0.6
SPY_COST = 0.001
MIN_VOL = 0.15  # annualised; below this a stock is usually pinned by a pending buyout, not trading freely

METHODS = {
    "M1": "Steady uptrend",
    "M2": "12-1 momentum",
    "M3": "Low-volatility uptrend",
    "M4": "Dip in an uptrend",
    "M5": "Steady uptrend, on a dip",
}


@dataclass(frozen=True)
class Profile:
    key: str
    title: str
    out_name: str
    cache_tag: str
    cost: float                       # round trip
    universe_size: int
    now_min_price: float              # universe candidates, by today's price
    now_max_price: float | None
    now_min_dv: float                 # median daily dollar volume, last ~3 months
    elig_min_price: float | None      # eligibility on each historical date
    elig_max_price: float | None
    elig_min_dv: float
    break_up: float                   # one-day move treated as a data break
    break_down: float
    ret_clip: tuple = (-0.95, 3.0)    # cap single-stock outcomes so one squeeze can't dominate averages
    min_history: float = 0.6          # share of the 5 years a stock must have traded

    @property
    def out(self) -> Path:
        return MODELS / self.out_name


PROFILES = {
    "steady": Profile("steady", "Steady Uptrend", "top_odds.json", "top", 0.001, 800,
                      10.0, None, 0.0, None, None, 0.0, 1.0, -0.6),
    # Candidates up to $20 today so stocks that were under $5 and later rose are not dropped (that would
    # bias the test against the method); eligibility is decided date by date.
    "under5": Profile("under5", "Under $5 Uptrend", "top_odds_under5.json", "u5", 0.005, 2500,
                      0.5, 20.0, 1_000_000, 1.0, 5.0, 1_000_000, 3.0, -0.85, min_history=0.3),
}


def last_complete_day() -> date:
    """Today once the close is in (16:30 ET), otherwise yesterday."""
    now = pd.Timestamp.now(tz="America/New_York")
    return now.date() if now.hour * 60 + now.minute >= 16 * 60 + 30 else now.date() - timedelta(days=1)


_erf = np.vectorize(math.erf)


def phi(x):
    return 0.5 * (1 + _erf(np.asarray(x, dtype=float) / math.sqrt(2)))


# ------------------------------------------------------------------ data
def universe(data: HistoricalData, p: Profile, log=print) -> list[str]:
    """Liquid common stocks for a profile, ranked by median daily dollar volume over ~3 months."""
    import scanner
    commons = scanner.MarketScanner(config.API_KEY, config.SECRET_KEY, config.DATA_API_KEY,
                                    config.DATA_SECRET_KEY, log=lambda m: None).refresh_universe(force=True)
    end = last_complete_day()
    recent = data.daily(commons, end - timedelta(days=95), end, tag=f"liq{len(commons)}")
    recent = recent.assign(dv=recent["close"] * recent["volume"])
    g = recent.groupby("symbol").agg(px=("close", "last"), dv=("dv", "median"), n=("dv", "size"))
    keep = (g["px"] >= p.now_min_price) & (g["n"] >= 40) & (g["dv"] >= p.now_min_dv)
    if p.now_max_price is not None:
        keep &= g["px"] < p.now_max_price
    g = g[keep].sort_values("dv", ascending=False)
    log(f"[{p.title}] universe: top {min(p.universe_size, len(g))} of {len(g)} candidate stocks")
    return g.head(p.universe_size).index.tolist()


def load_bars(data: HistoricalData, symbols: list[str], tag: str) -> pd.DataFrame:
    end = last_complete_day()
    return data.daily(symbols, end - timedelta(days=int(YEARS * 365.25) + 30), end, tag=f"{tag}{len(symbols)}")


def load_prices(bars: pd.DataFrame, p: Profile | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(close, dollar_volume) wide frames, cleaned."""
    p = p or PROFILES["steady"]
    close = bars.pivot_table(index="date", columns="symbol", values="close").sort_index()
    vol = bars.pivot_table(index="date", columns="symbol", values="volume").sort_index().reindex_like(close)
    close = clean_prices(close, p.break_up, p.break_down).dropna(axis=1, thresh=int(len(close) * p.min_history))
    return close, (close * vol.reindex_like(close))


def clean_prices(wide: pd.DataFrame, break_up: float = 1.0, break_down: float = -0.6) -> pd.DataFrame:
    """Remove histories that aren't real trading: a one-day move beyond the break thresholds
    (bankruptcy relistings, bad prints) cuts off everything before it, and long flat stretches
    (pre-listing placeholder prices) are blanked."""
    wide = wide.copy()
    r = wide.pct_change()
    for sym in wide.columns:
        breaks = r.index[(r[sym] > break_up) | (r[sym] < break_down)]
        if len(breaks):
            wide.loc[: breaks[-1], sym] = np.nan
    flat = wide.diff().eq(0).astype(int).rolling(10).sum().ge(10)  # 10 sessions with no price change
    return wide.mask(flat)


def eligibility(close: pd.DataFrame, dv: pd.DataFrame, p: Profile) -> pd.DataFrame:
    ok = close.notna()
    if p.elig_min_price is not None:
        ok &= close >= p.elig_min_price
    if p.elig_max_price is not None:
        ok &= close < p.elig_max_price
    if p.elig_min_dv:
        ok &= dv.rolling(20, min_periods=15).median() >= p.elig_min_dv
    return ok


def index_benchmark(data: HistoricalData, dates, cut) -> dict:
    """How often SPY (an S&P 500 index fund) rose over each horizon, on the same holdout dates."""
    end = last_complete_day()
    spy = data.daily(["SPY"], end - timedelta(days=int(YEARS * 365.25) + 30), end, tag="spy5y")
    c = spy.set_index("date")["close"].sort_index()
    out = {}
    for h_label, h in HORIZONS.items():
        fwd = (c.shift(-h) / c - 1 - SPY_COST).reindex([d for d in dates if d >= cut]).dropna()
        if len(fwd):
            out[h_label] = {"hit": float((fwd > 0).mean()), "ret": float(fwd.mean()), "big_loss": float((fwd < -0.05).mean())}
    return out


# ------------------------------------------------------------------ features & scores
def features(close: pd.DataFrame) -> dict:
    logret = np.log(close).diff()
    return {
        "close": close,
        "r12_1": close.shift(21) / close.shift(252) - 1,
        "r1m": close / close.shift(21) - 1,
        "mu": logret.shift(21).rolling(231, min_periods=200).mean(),   # daily drift, 12-1 months
        "sig": logret.rolling(60, min_periods=50).std(),               # daily volatility
        "above200": close > close.rolling(200, min_periods=180).mean(),
    }


def _steady(f: dict, elig: pd.DataFrame | None = None) -> pd.DataFrame:
    mu = f["mu"]
    centre = (mu.where(elig) if elig is not None else mu).median(axis=1)  # shrink toward eligible peers
    return 0.5 * mu.add(centre, axis=0) / f["sig"]


def scores(f: dict, method: str, elig: pd.DataFrame | None = None) -> pd.DataFrame:
    """Higher = more attractive. NaN = not eligible that day."""
    live = f["sig"] * math.sqrt(252) >= MIN_VOL
    if elig is not None:
        live &= elig
    return _raw_scores(f, method, elig).where(live)


def _raw_scores(f: dict, method: str, elig: pd.DataFrame | None = None) -> pd.DataFrame:
    if method == "M1":
        return _steady(f, elig)
    if method == "M2":
        return f["r12_1"]
    if method == "M3":
        return (-f["sig"]).where(f["above200"])
    if method == "M4":
        return (-f["r1m"]).where(f["above200"] & (f["r12_1"] > 0))
    if method == "M5":
        r1m = f["r1m"]
        dip = r1m.le((r1m.where(elig) if elig is not None else r1m).median(axis=1), axis=0)
        return _steady(f, elig).where(dip)
    raise ValueError(method)


# ------------------------------------------------------------------ walk-forward backtest
def backtest(close: pd.DataFrame, f: dict, method: str, step: int = 5, cost: float = 0.001,
             elig: pd.DataFrame | None = None, ret_clip: tuple = (-0.95, 3.0), min_universe: int = 100) -> pd.DataFrame:
    """One row per (rebalance date, horizon): top-10 hit rate / mean return vs the eligible universe."""
    sc = scores(f, method, elig)
    dates = close.index[260::step]
    rows = []
    for h_label, h in HORIZONS.items():
        fwd = (close.shift(-h) / close - 1 - cost).clip(*ret_clip)
        for d in dates:
            fr = fwd.loc[d].dropna()
            if elig is not None:
                fr = fr[elig.loc[d].reindex(fr.index).fillna(False).astype(bool)]
            if len(fr) < min_universe:
                continue
            s = sc.loc[d].reindex(fr.index).dropna()
            if len(s) < TOP_N:
                continue
            picks = fr[s.nlargest(TOP_N).index]
            rows.append({"date": d, "horizon": h_label, "hit": (picks > 0).mean(), "ret": picks.mean(),
                         "med": picks.median(), "big_loss": (picks < -0.05).mean(),
                         "u_hit": (fr > 0).mean(), "u_ret": fr.mean()})
    return pd.DataFrame(rows)


def block_ci(diff: pd.Series, block: int, n_boot: int = 2000, seed: int = 7) -> tuple[float, float, float]:
    """Moving-block bootstrap of the mean (overlapping horizons make nearby dates dependent)."""
    x = diff.to_numpy()
    if len(x) < block * 3:
        return float(x.mean()), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(len(x) / block))
    starts = rng.integers(0, len(x) - block + 1, size=(n_boot, n_blocks))
    idx = (starts[:, :, None] + np.arange(block)).reshape(n_boot, -1)[:, : len(x)]
    means = x[idx].mean(axis=1)
    return float(x.mean()), float(np.quantile(means, 0.05)), float(np.quantile(means, 0.95))


def summarize(bt: pd.DataFrame) -> dict:
    out = {}
    for h_label, h in HORIZONS.items():
        b = bt[bt["horizon"] == h_label] if len(bt) else bt
        if b.empty:
            continue
        block = max(2, h // 5 + 2)
        lift, lo, hi = block_ci(b["hit"] - b["u_hit"], block)
        rlift, rlo, rhi = block_ci(b["ret"] - b["u_ret"], block)
        out[h_label] = {"periods": len(b), "hit": float(b["hit"].mean()), "u_hit": float(b["u_hit"].mean()),
                        "hit_lift": lift, "hit_lift_ci": [lo, hi],
                        "ret": float(b["ret"].mean()), "med": float(b["med"].median()), "u_ret": float(b["u_ret"].mean()),
                        "ret_lift": rlift, "ret_lift_ci": [rlo, rhi], "big_loss": float(b["big_loss"].mean())}
    return out


def _own_odds(bars: pd.DataFrame, sym: str) -> dict:
    """This stock's own-history odds (same model as the single-ticker cards)."""
    import assessment
    b = bars[bars["symbol"] == sym].sort_values("timestamp").set_index("timestamp")
    o = assessment.forward_odds(b)
    if not o.get("ok"):
        return {}
    return {h["label"]: {"p_up": h["p_up"], "usd_position": h["usd_position"], "usd_per_share": h["usd_per_share"],
                         "similar_days": h["similar_days"]} for h in o["horizons"]}


# ------------------------------------------------------------------ main job
def run(profile: str = "steady", log=print) -> dict:
    p = PROFILES[profile]
    data = HistoricalData(log=log)
    bars = load_bars(data, universe(data, p, log), p.cache_tag)
    close, dv = load_prices(bars, p)
    elig = eligibility(close, dv, p) if (p.elig_min_price or p.elig_max_price or p.elig_min_dv) else None
    log(f"[{p.title}] prices: {close.shape[1]} stocks x {close.shape[0]} days ({close.index[0]} -> {close.index[-1]})")
    f = features(close)

    results = {}
    for m in METHODS:
        bt = backtest(close, f, m, cost=p.cost, elig=elig, ret_clip=p.ret_clip)
        if bt.empty:
            results[m] = {"selection": {}, "holdout": {}, "cut": str(close.index[-1])}
            continue
        dates = sorted(bt["date"].unique())
        cut = dates[int(len(dates) * SELECTION_SHARE)]
        results[m] = {"selection": summarize(bt[bt["date"] < cut]), "holdout": summarize(bt[bt["date"] >= cut]),
                      "cut": str(cut)}
        for part in ("selection", "holdout"):
            s = results[m][part].get("1 month", {})
            log(f"  {m} {METHODS[m]:<26} {part:<9} 1-month hit {s.get('hit', 0) * 100:.1f}% vs all "
                f"{s.get('u_hit', 0) * 100:.1f}% | return {s.get('ret', 0) * 100:+.2f}% vs {s.get('u_ret', 0) * 100:+.2f}% "
                f"| >5% loss {s.get('big_loss', 0) * 100:.0f}%")

    # Choose on the selection period only: best 1-month hit-rate lift among methods whose return lift
    # is also positive there.
    def sel_key(m):
        s = results[m]["selection"].get("1 month", {})
        return (s.get("ret_lift", -1) > 0, s.get("hit_lift", -1))
    chosen = max(METHODS, key=sel_key)
    hold = results[chosen]["holdout"].get("1 month", {})
    beats = hold.get("hit_lift", 0) > 0 and hold.get("ret_lift", 0) > 0
    proven = beats and hold.get("hit_lift_ci", [-1])[0] > 0

    bt_dates = sorted(close.index[260::5])
    index = index_benchmark(data, bt_dates, date.fromisoformat(results[chosen]["cut"][:10]))

    # Today's ranking with the chosen method.
    last = close.index[-1]
    sc = scores(f, chosen, elig).loc[last].dropna().sort_values(ascending=False)
    top = []
    for sym in sc.index[:TOP_N]:
        top.append({
            "symbol": sym, "price": float(close.loc[last, sym]), "score": float(sc[sym]),
            "r1m": float(f["r1m"].loc[last, sym]), "r12_1": float(f["r12_1"].loc[last, sym]),
            "vol": float(f["sig"].loc[last, sym] * math.sqrt(252)), "above200": bool(f["above200"].loc[last, sym]),
            "odds": _own_odds(bars, sym),
        })
    eligible_today = int(elig.loc[last].sum()) if elig is not None else int(close.loc[last].notna().sum())
    model = {
        "profile": p.key, "title": p.title,
        "generated": datetime.now().isoformat(timespec="minutes"), "as_of": str(last),
        "universe": eligible_today, "universe_total": int(close.shape[1]),
        "chosen": chosen, "chosen_name": METHODS[chosen],
        "beats_average": bool(beats), "proven": bool(proven), "cost_round_trip": p.cost,
        "methods": {m: {"name": METHODS[m], **results[m]} for m in METHODS}, "top": top, "index": index,
    }
    MODELS.mkdir(exist_ok=True)
    p.out.write_text(json.dumps(model, indent=1, default=float), encoding="utf-8")
    log(f"[{p.title}] chosen: {chosen} {METHODS[chosen]} (beats average on holdout: {beats}, proven: {proven})")
    log(f"[{p.title}] top {TOP_N}: {', '.join(t['symbol'] for t in top)}")
    log(f"Saved {p.out}")
    _prune_cache()
    return model


def run_all(log=print) -> dict:
    return {k: run(k, log) for k in PROFILES}


def _prune_cache(keep: int = 2):
    """The daily job writes a new 5-year file each day; keep only the newest few per kind."""
    from research.data import CACHE
    for prefix in ["daily_liq", "daily_spy5y_"] + [f"daily_{p.cache_tag}" for p in PROFILES.values()]:
        files = sorted(CACHE.glob(f"{prefix}*.parquet"), key=lambda f: f.stat().st_mtime, reverse=True)
        for old in files[keep:]:
            try:
                old.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    which = sys.argv[1:] or list(PROFILES)
    for k in which:
        run(k)
