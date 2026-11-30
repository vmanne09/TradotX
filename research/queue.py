"""Research queue: strategy ideas, each replayed the same honest way and scored against simply holding SPY.

    python -m research.queue          # run every idea, write models/research_queue.json

How an idea is judged (identical for all, fixed in advance, no tuning):
  * Universe: the ~800 most liquid US stocks priced $10+, 5 years of daily closes (same data as the
    Steady Uptrend list). Every rule uses only prices known at that day's close.
  * Each rebalance day the idea picks its top 10 stocks (or, for market-timing ideas, decides SPY or
    cash) from that day's close, BUYS AT THE NEXT DAY'S CLOSE (no filling at the very price that
    triggered the signal), holds for its holding period, then picks again. Equal weight, 0.20%
    round-trip cost. Holding periods don't overlap, so each period is an independent bet.
  * The SPY benchmark is bought on the same days and held for the same periods.
  * Development = the older 60% of periods, holdout = the newest 40%. Ideas are pre-registered, so the
    holdout is a clean out-of-sample check; the verdict uses the holdout only.
  * Verdict: "Beats SPY" only if the 90% confidence interval of the holdout edge is above zero AND the
    development edge was positive too (an edge that only shows up in one era is a warning sign);
    "Promising, unproven" if the holdout edge is positive but could be luck; otherwise "Doesn't beat SPY".
    Even "Beats SPY" means "worth a paper test", not "proven": see the survivorship caveat.

Caveat: the universe is today's listed stocks, so names that were delisted are missing (survivorship
bias). That flatters stock-picking ideas, so a small positive edge should be read as zero.
"""
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

MODELS = Path(__file__).resolve().parent.parent / "models"
OUT = MODELS / "research_queue.json"
TOP_N = 10
COST = 0.002
LAG = 1  # sessions between the signal close and the buy
DEV_SHARE = 0.6
MIN_HOLDOUT_PERIODS = 20


@dataclass
class Idea:
    id: str
    name: str
    family: str
    hypothesis: str
    source: str
    hold: int                  # trading days per holding period
    kind: str = "picks"        # "picks": top-N stocks by score; "timing": SPY when signal is on, else cash
    signal: object = None      # picks: f(feats) -> score DataFrame (higher = buy). timing: f(spy_close) -> bool Series
    status: str = "ready"      # "ready" (runs) or "backlog" (needs data we don't have yet)
    needs: str = ""


# ------------------------------------------------------------------ features
def feats(close: pd.DataFrame, dv: pd.DataFrame) -> dict:
    ret1 = close.pct_change()
    up, down = ret1.clip(lower=0), (-ret1).clip(lower=0)
    rs2 = up.rolling(2).mean() / down.rolling(2).mean().replace(0, np.nan)
    return {
        "close": close,
        "r5": close / close.shift(5) - 1,
        "r1m": close / close.shift(21) - 1,
        "r12_1": close.shift(21) / close.shift(252) - 1,
        "sig60": np.log(close).diff().rolling(60, min_periods=50).std(),
        "above200": close > close.rolling(200, min_periods=180).mean(),
        "hi52": close / close.rolling(252, min_periods=230).max(),
        "rsi2": 100 - 100 / (1 + rs2),
        "dv_ratio": dv / dv.rolling(50, min_periods=40).median().shift(1),
        "ret1": ret1,
    }


def _steady_uptrend(f):
    mu = np.log(f["close"]).diff().shift(21).rolling(231, min_periods=200).mean()
    return 0.5 * mu.add(mu.median(axis=1), axis=0) / f["sig60"]


def _volume_shock(f):
    """A recent day with 3x normal dollar volume and a +4% close: a news or earnings jump, held for drift."""
    shock = (f["dv_ratio"] >= 3) & (f["ret1"] >= 0.04)
    recent = shock.rolling(5, min_periods=1).max().astype(bool)
    return f["r5"].where(recent)


IDEAS = [
    Idea("Q0", "Steady Uptrend (live baseline)", "Trend",
         "Stocks rising steadily with small swings keep rising. The live Steady Uptrend agent's ranking, "
         "scored here on the same yardstick as every new idea.",
         "TradotX Top-10 method M1", 21, signal=_steady_uptrend),
    Idea("Q1", "Short-term reversal in uptrends", "Mean reversion",
         "The worst 5-day losers that are still above their 200-day average bounce back within a week.",
         "Lehmann (1990); Jegadeesh (1990)", 5,
         signal=lambda f: (-f["r5"]).where(f["above200"])),
    Idea("Q2", "Near 52-week high", "Trend",
         "Stocks trading closest to their 52-week high keep outperforming: investors anchor on the high and "
         "under-react to good news.", "George & Hwang (2004), Journal of Finance", 21,
         signal=lambda f: f["hi52"]),
    Idea("Q3", "Low-volatility anomaly", "Risk",
         "The calmest stocks earn as much as or more than the wild ones, with far smaller swings.",
         "Baker, Bradley & Wurgler (2011); Frazzini & Pedersen (2014)", 21,
         signal=lambda f: -f["sig60"]),
    Idea("Q4", "Volume-shock drift", "Event drift",
         "After a big-volume jump (often earnings or news), prices keep drifting the same way for weeks.",
         "Bernard & Thomas (1989) post-earnings drift; Gervais, Kaniel & Mingelgrin (2001)", 21,
         signal=_volume_shock),
    Idea("Q5", "RSI(2) oversold in uptrends", "Mean reversion",
         "In a long-term uptrend, a 2-day RSI under 10 marks a short-lived panic that reverses within days.",
         "Connors & Alvarez (2009), Short Term Trading Strategies That Work", 5,
         signal=lambda f: (-f["rsi2"]).where(f["above200"] & (f["rsi2"] < 10))),
    Idea("Q6", "SPY trend filter", "Market timing",
         "Hold SPY only while it's above its 200-day average, cash otherwise: misses some upside but sidesteps "
         "the worst crashes.", "Faber (2007); Moskowitz, Ooi & Pedersen (2012)", 21, kind="timing",
         signal=lambda spy: spy > spy.rolling(200, min_periods=180).mean()),
    Idea("B1", "Post-earnings drift (true earnings dates)", "Event drift",
         "Stocks that beat earnings estimates keep drifting up for 60 days.", "Bernard & Thomas (1989)", 21,
         status="backlog", needs="an earnings calendar with estimates (not in Alpaca's free data)"),
    Idea("B2", "Sector rotation", "Trend",
         "The strongest sectors over 6 months keep leading for the next month.", "Moskowitz & Grinblatt (1999)",
         21, status="backlog", needs="sector labels for each stock"),
    Idea("B3", "Overnight vs. daytime returns", "Market structure",
         "Most of the market's gain happens overnight; holding only from close to open captures it.",
         "Lou, Polk & Skouras (2019), Journal of Financial Economics", 1, status="backlog",
         needs="open prices in the research data set (easy to add)"),
]


# ------------------------------------------------------------------ evaluation
def periods(index, hold: int, warmup: int = 260) -> list:
    """Non-overlapping rebalance dates: every `hold` sessions after the warm-up, with a full period left."""
    return list(index[warmup:len(index) - hold - LAG:hold])


def _fwd(x, hold: int):
    """Return from the close LAG sessions after the signal to `hold` sessions after that."""
    return x.shift(-hold - LAG) / x.shift(-LAG) - 1


def run_picks(close: pd.DataFrame, score: pd.DataFrame, spy: pd.Series, hold: int) -> pd.DataFrame:
    fwd, spy_fwd = _fwd(close, hold), _fwd(spy, hold)
    rows = []
    for d in periods(close.index, hold):
        s = score.loc[d].dropna()
        r = fwd.loc[d].reindex(s.index).dropna()
        if r.empty or d not in spy_fwd.index or pd.isna(spy_fwd.loc[d]):
            continue
        picks = r[s.reindex(r.index).nlargest(TOP_N).index].clip(-0.95, 3.0)
        rows.append({"date": d, "ret": float(picks.mean()) - COST, "spy": float(spy_fwd.loc[d]) - COST,
                     "n": int(len(picks))})
    return pd.DataFrame(rows)


def run_timing(spy: pd.Series, on: pd.Series, hold: int) -> pd.DataFrame:
    spy_fwd = _fwd(spy, hold)
    rows = []
    for d in periods(spy.index, hold):
        if pd.isna(spy_fwd.loc[d]):
            continue
        in_mkt = bool(on.loc[d]) if not pd.isna(on.loc[d]) else False
        rows.append({"date": d, "ret": float(spy_fwd.loc[d]) - COST if in_mkt else 0.0,
                     "spy": float(spy_fwd.loc[d]) - COST, "n": int(in_mkt)})
    return pd.DataFrame(rows)


def _ci(x: np.ndarray, n_boot: int = 4000, seed: int = 11) -> tuple[float, float]:
    """90% bootstrap interval of the mean (periods don't overlap, so a plain bootstrap is fine)."""
    if len(x) < 5:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    means = x[rng.integers(0, len(x), size=(n_boot, len(x)))].mean(axis=1)
    return float(np.quantile(means, 0.05)), float(np.quantile(means, 0.95))


def _maxdd(rets: pd.Series) -> float:
    eq = (1 + rets).cumprod()
    return float((eq / eq.cummax() - 1).min()) if len(eq) else 0.0


def score_periods(p: pd.DataFrame, hold: int) -> dict:
    if p.empty:
        return {"periods": 0}
    edge = (p["ret"] - p["spy"]).to_numpy()
    lo, hi = _ci(edge)
    per_year = 252 / hold
    return {
        "periods": int(len(p)), "start": str(p["date"].iloc[0])[:10], "end": str(p["date"].iloc[-1])[:10],
        "ret": float(p["ret"].mean()), "spy": float(p["spy"].mean()), "edge": float(edge.mean()),
        "edge_ci": [lo, hi], "beat_rate": float((edge > 0).mean()), "win_rate": float((p["ret"] > 0).mean()),
        "ann_ret": float((1 + p["ret"]).prod() ** (per_year / len(p)) - 1),
        "ann_spy": float((1 + p["spy"]).prod() ** (per_year / len(p)) - 1),
        "maxdd": _maxdd(p["ret"]), "spy_maxdd": _maxdd(p["spy"]),
        "years": {str(y): float(g.mean()) for y, g in
                  pd.Series(edge, index=pd.to_datetime(p["date"]).dt.year.to_numpy()).groupby(level=0)},
    }


def verdict(h: dict, dev: dict | None = None) -> tuple[str, str]:
    """(label, tone) from holdout stats, with the development edge as a consistency check."""
    if h.get("periods", 0) < MIN_HOLDOUT_PERIODS:
        return "Not enough data", "neutral"
    lo = h["edge_ci"][0]
    if lo == lo and lo > 0 and (dev or {}).get("edge", 1) > 0:
        return "Beats SPY", "good"
    if h["edge"] > 0:
        return "Promising, unproven", "warn"
    return "Doesn't beat SPY", "bad"


def evaluate(idea: Idea, close: pd.DataFrame, f: dict, spy: pd.Series) -> dict:
    if idea.kind == "timing":
        p = run_timing(spy, idea.signal(spy), idea.hold)
    else:
        p = run_picks(close, idea.signal(f), spy, idea.hold)
    if p.empty:
        return {"status": "failed", "error": "no periods"}
    cut = int(len(p) * DEV_SHARE)
    dev, hold = p.iloc[:cut], p.iloc[cut:]
    h, d = score_periods(hold, idea.hold), score_periods(dev, idea.hold)
    label, tone = verdict(h, d)
    curve = hold.assign(strat=1000 * (1 + hold["ret"]).cumprod(), bench=1000 * (1 + hold["spy"]).cumprod())
    return {"status": "done", "verdict": label, "tone": tone, "dev": d, "holdout": h,
            "curve": [{"date": str(r.date)[:10], "strat": round(r.strat, 2), "spy": round(r.bench, 2)}
                      for r in curve.itertuples(index=False)]}


def _meta(idea: Idea) -> dict:
    return {"id": idea.id, "name": idea.name, "family": idea.family, "hypothesis": idea.hypothesis,
            "source": idea.source, "hold": idea.hold, "kind": idea.kind, "needs": idea.needs}


def load_data(log=print):
    """(close, dollar volume, SPY close) for the Steady Uptrend universe; reuses the Top-10 cache."""
    from research import top_odds as to
    from research.data import HistoricalData
    data = HistoricalData(log=log)
    p = to.PROFILES["steady"]
    syms = to.universe(data, p, log=log)
    close, dv = to.load_prices(to.load_bars(data, syms, p.cache_tag), p)
    end = to.last_complete_day()
    spy = data.daily(["SPY"], end - pd.Timedelta(days=int(to.YEARS * 365.25) + 30), end, tag="spy5y")
    spy = spy.set_index("date")["close"].sort_index()
    spy = spy.reindex(close.index).ffill()
    return close, dv, spy


def run(log=print, ideas=None) -> dict:
    ideas = ideas or IDEAS
    close, dv, spy = load_data(log)
    f = feats(close, dv)
    out = []
    for idea in ideas:
        row = _meta(idea)
        if idea.status == "backlog":
            row.update(status="backlog")
        else:
            try:
                row.update(evaluate(idea, close, f, spy))
            except Exception as exc:
                row.update(status="failed", error=str(exc))
            log(f"  {idea.id} {idea.name}: {row.get('verdict', row['status'])}")
        out.append(row)
    result = {"generated": datetime.now().isoformat(timespec="seconds"), "as_of": str(close.index[-1])[:10],
              "universe": int(close.shape[1]), "first_day": str(close.index[0])[:10], "top_n": TOP_N,
              "cost": COST, "lag": LAG, "dev_share": DEV_SHARE, "ideas": out}
    MODELS.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    try:  # the Reversal agent buys tomorrow from today's Q1 ranking
        import reversal
        reversal.write_picks(close, f)
    except Exception as exc:
        log(f"Could not write the Reversal pick list: {exc}")
    return result


def load() -> dict | None:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        return None


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    res = run()
    for r in res["ideas"]:
        h = r.get("holdout", {})
        if h.get("periods"):
            print(f"{r['id']:3} {r['name'][:38]:38} {r['verdict']:20} edge/period {h['edge'] * 100:+.2f}% "
                  f"(90% CI {h['edge_ci'][0] * 100:+.2f}..{h['edge_ci'][1] * 100:+.2f}) "
                  f"ann {h['ann_ret'] * 100:+.1f}% vs SPY {h['ann_spy'] * 100:+.1f}%  n={h['periods']}")
        else:
            print(f"{r['id']:3} {r['name'][:38]:38} {r['status']}")
