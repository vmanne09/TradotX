"""Test research-backed ideas on our own data, in dollars, without fooling ourselves.

    python -m research.ideas

1. ORB on Stocks in Play (Zarattini, Barbon & Aziz 2024): 3 pre-registered variants, chosen on the
   older 70% of days and judged on the newest 30%.
2. Market intraday momentum (Gao, Han, Li & Zhou 2018, JFE): if SPY is up from the prior close to
   10:00, buy SPY for the last 30 minutes. One rule, no tuning.
3. Market stress / geopolitical-shock behaviour (Caldara & Iacoviello 2022 AER; Deutsche Bank/LPL
   event studies): how swing entries did when SPY was in a drawdown or volatile, and whether
   volatility-managed sizing (Moreira & Muir 2017, JF) would have helped, using SPY stress as the
   market's reaction to shocks.
"""
from datetime import date, time as dtime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from research import stats
from research.data import HistoricalData
from research.momentum_replay import Costs
from research.orb_replay import OrbParams, run_variants as run_orb
from research.run import ACCOUNT_USD, POSITION_USD, REPORTS, fmt_summary, md_table, usd, verdict

ORB_VARIANTS = {
    "O1 paper rules: 5-min range, stop 10% ATR": OrbParams(),
    "O2 5-min range, stop 25% ATR": OrbParams(stop_atr_frac=0.25),
    "O3 15-min range, stop 25% ATR": OrbParams(range_minutes=15, stop_atr_frac=0.25),
}


def per_week(t: pd.DataFrame, days: int) -> str:
    return usd(t["ret"].sum() * POSITION_USD / (days / 5)) if len(t) else "$0.00"


def orb_section(days: int) -> list[str]:
    res = run_orb(ORB_VARIANTS, days=days)
    all_days = sorted({d for t in res.values() if len(t) for d in t["date"]})
    if not all_days:
        return ["## 1. ORB on Stocks in Play", "No trades."]
    cut = all_days[int(len(all_days) * 0.7)]
    rows, split = [], {}
    for name, t in res.items():
        sel, hold = (t[t["date"] < cut], t[t["date"] >= cut]) if len(t) else (t, t)
        split[name] = (sel, hold)
        s = stats.summarize(sel) if len(sel) else {"trades": 0}
        rows.append({"variant": name, "trades": s.get("trades", 0), "win%": round(s.get("win_rate", 0) * 100, 1),
                     "EV/trade": usd(s.get("ev", 0) * POSITION_USD), "P(EV>0)": f"{s.get('prob_ev_positive', 0) * 100:.0f}%"})
        res[name].to_csv(REPORTS / f"orb_{name.split()[0]}_{date.today()}.csv", index=False)
    eligible = [r for r in rows if r["trades"] >= 40]
    lines = ["## 1. Opening Range Breakout on Stocks in Play", "",
             f"Selection period: before {cut}. Holdout: {cut} onward (not used to choose).", "",
             "### Selection period", md_table(pd.DataFrame(rows), index=False), ""]
    if not eligible:
        return lines + ["Not enough trades to choose a variant."]
    chosen = max(eligible, key=lambda r: float(r["EV/trade"].replace("$", "").replace("+", "")))["variant"]
    hold = split[chosen][1]
    s = stats.summarize(hold) if len(hold) else {"trades": 0}
    lines += [f"**Chosen: {chosen}**", "", "### Holdout (honest estimate)", *fmt_summary(s),
              f"- Per week: {per_week(hold, len([d for d in all_days if d >= cut]))}",
              f"- Verdict: **{verdict(s)}**", ""]
    if len(hold):
        avg_stop = hold["stop_pct"].mean()
        lines.append(f"- Average stop distance {avg_stop * 100:.2f}% vs ~0.15% round-trip cost per trade.")
    return lines


def spy_intraday_section(days: int = 250) -> list[str]:
    data = HistoricalData()
    end = date.today() - timedelta(days=1)
    daily = data.daily(["SPY"], end - timedelta(days=int(days * 1.5) + 10), end, tag="spy")
    daily = daily.sort_values("date")
    daily["prev_close"] = daily["close"].shift(1)
    costs = Costs(half_spread=0.00005, slippage=0.0001)  # SPY: penny spread on a ~$600+ price
    rows = []
    for _, d in daily.dropna(subset=["prev_close"]).tail(days).iterrows():
        m = data.minute_day(["SPY"], d["date"])
        if m.empty:
            continue
        m = m.set_index(m["timestamp"].dt.time)
        try:
            p10 = m.loc[:dtime(9, 59), "close"].iloc[-1]
            buy = m.loc[dtime(15, 30):, "open"].iloc[0]
            sell = m.loc[:dtime(15, 59), "close"].iloc[-1]
        except IndexError:
            continue
        r1 = p10 / d["prev_close"] - 1
        ret = sell * (1 - costs.slippage) / (buy * (1 + costs.half_spread + costs.slippage)) - 1
        rows.append({"date": d["date"], "r1": r1, "ret": ret, "filled": True})
    t = pd.DataFrame(rows)
    if t.empty:
        return ["## 2. Market intraday momentum (SPY)", "No data."]
    up, down = t[t["r1"] > 0], t[t["r1"] <= 0]
    s_up, s_all, s_down = stats.summarize(up), stats.summarize(t), stats.summarize(down)
    return ["## 2. Market intraday momentum (SPY, last 30 minutes)", "",
            f"{len(t)} trading days. Rule: buy SPY at 15:30 only if SPY is up from the prior close at 10:00.", "",
            "### Rule (SPY up at 10:00)", *fmt_summary(s_up), f"- Verdict: **{verdict(s_up)}**", "",
            f"- For contrast: every day {usd(s_all['ev'] * POSITION_USD)}/trade; "
            f"days SPY was down at 10:00 {usd(s_down['ev'] * POSITION_USD)}/trade", ""]


def stress_section(swing_csv: Path | None = None) -> list[str]:
    path = swing_csv or max(REPORTS.glob("swing_*.csv"), default=None)
    if path is None:
        return ["## 3. Market stress", "Run `python -m research.run swing` first."]
    trades = pd.read_csv(path, parse_dates=["date"])
    trades["date"] = trades["date"].dt.date
    end = date.today() - timedelta(days=1)
    spy = HistoricalData().daily(["SPY"], min(trades["date"]) - timedelta(days=120), end, tag="spy_long")
    spy = spy.sort_values("date").set_index("date")
    rets = spy["close"].pct_change()
    regime = pd.DataFrame({
        # Known at the prior close (shifted), so no look-ahead into the entry day.
        "drawdown": (spy["close"] / spy["close"].rolling(60).max() - 1).shift(1),
        "vol20": (rets.rolling(20).std() * np.sqrt(252)).shift(1),
    })
    t = trades.join(regime, on="date").dropna(subset=["drawdown", "vol20"])
    t["stress"] = np.where(t["drawdown"] <= -0.05, "SPY >=5% below 60-day high", "normal")
    t["vol_bucket"] = pd.cut(t["vol20"], [0, 0.12, 0.20, 9], labels=["calm <12%", "normal 12-20%", "volatile >20%"])

    def tbl(col):
        g = t.groupby(col, observed=True)["ret"]
        return pd.DataFrame({"trades": g.size(), "win%": (g.apply(lambda s: (s > 0).mean()) * 100).round(1),
                             "EV/trade": g.mean().map(lambda x: usd(x * POSITION_USD))})

    # Volatility-managed sizing: scale each trade by 15% / SPY's 20-day vol, capped to 0.5x-1.5x.
    w = (0.15 / t["vol20"]).clip(0.5, 1.5)
    fixed_eq = np.cumprod(1 + 0.25 * t["ret"].to_numpy())
    managed_eq = np.cumprod(1 + 0.25 * (w * t["ret"]).to_numpy())

    def dd(eq):
        return (eq / np.maximum.accumulate(eq) - 1).min()

    return ["## 3. Swing strategy under market stress (proxy for geopolitical shocks)", "",
            f"{len(t)} swing trades from `{path.name}`, tagged by SPY's state at the prior close.", "",
            "### By SPY drawdown", md_table(tbl("stress")), "",
            "### By SPY volatility", md_table(tbl("vol_bucket")), "",
            "### Volatility-managed sizing (Moreira & Muir 2017)",
            f"- Fixed size: total {usd((fixed_eq[-1] - 1) * ACCOUNT_USD)}, worst drawdown {usd(dd(fixed_eq) * ACCOUNT_USD)}",
            f"- Vol-managed (15% / SPY vol, 0.5x-1.5x): total {usd((managed_eq[-1] - 1) * ACCOUNT_USD)}, "
            f"worst drawdown {usd(dd(managed_eq) * ACCOUNT_USD)}", ""]


def main():
    REPORTS.mkdir(exist_ok=True)
    lines = [f"# Research-backed ideas, tested on our data ({date.today()})", "",
             f"Dollar figures assume ${POSITION_USD:,.0f} per trade on the ${ACCOUNT_USD:,.0f} paper account.", ""]
    lines += orb_section(120)
    lines += spy_intraday_section(250)
    lines += stress_section()
    out = REPORTS / f"ideas_{date.today()}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
