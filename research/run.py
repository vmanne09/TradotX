"""Run a replay and write a report.

    python -m research.run momentum --days 60
    python -m research.run swing --years 2

Writes reports/<strategy>_<date>.md and .csv. For momentum it also saves models/momentum_ev.json,
which the live bot's EV filter reads.
"""
import argparse
from datetime import date
from pathlib import Path

import pandas as pd

import config
from research import stats

REPORTS = Path(__file__).resolve().parent.parent / "reports"


def md_table(df: pd.DataFrame, index: bool = True) -> str:
    df = df.reset_index() if index else df
    cols = [str(c) for c in df.columns]
    rows = [" | ".join(str(v) for v in r) for r in df.itertuples(index=False)]
    return "\n".join(["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] + [f"| {r} |" for r in rows])


def pct(x):
    return f"{x * 100:+.2f}%"


ACCOUNT_USD = config.BASE_CAPITAL      # $1,000 paper account
POSITION_USD = ACCOUNT_USD * 0.25       # live sizing: 25% of equity per trade


def usd(x: float) -> str:
    return f"{'-' if x < 0 else '+'}${abs(x):,.2f}"


def fmt_summary(s: dict) -> list[str]:
    if not s.get("trades"):
        return ["- No trades."]
    lo, hi = s["ev_ci90"]
    p = POSITION_USD
    return [
        f"- Trades: **{s['trades']}**, win rate **{s['win_rate'] * 100:.1f}%**",
        f"- Avg win {pct(s['avg_win'])} ({usd(s['avg_win'] * p)}), avg loss {pct(s['avg_loss'])} "
        f"({usd(s['avg_loss'] * p)}), profit factor {s['profit_factor']:.2f}",
        f"- **Expected value per trade (after costs): {pct(s['ev'])} = {usd(s['ev'] * p)} on a ${p:,.0f} position** "
        f"(90% range {usd(lo * p)} to {usd(hi * p)}; chance the true EV is positive: {s['prob_ev_positive'] * 100:.0f}%)",
        f"- On the ${ACCOUNT_USD:,.0f} account: total {usd(s['total_return_at_alloc'] * ACCOUNT_USD)} "
        f"({pct(s['total_return_at_alloc'])}), worst drawdown {usd(s['max_drawdown_at_alloc'] * ACCOUNT_USD)}",
    ]


def verdict(s: dict) -> str:
    if not s.get("trades"):
        return "No trades to judge."
    if s["trades"] < 30:
        return "Too few trades to judge; treat any edge as unproven."
    if s["ev_ci90"][0] > 0:
        return "Positive edge that holds up statistically (the whole 90% range is above zero)."
    if s["ev_ci90"][1] < 0:
        return "Negative edge: the rules lose money after costs on this history."
    return "Inconclusive: the expected value could be positive or negative; not a proven edge."


def report_momentum(days: int):
    from research import momentum_replay
    trades = momentum_replay.run(days=days)
    filled = trades[trades["filled"] == True] if len(trades) else trades  # noqa: E712
    s = stats.summarize(filled) if len(filled) else {"trades": 0}
    lines = [f"# Momentum replay: last {days} trading days", "",
             f"Run {date.today()} · SIP data · costs: half-spread 0.05% + slippage 0.05% per fill", "",
             "## Result", *fmt_summary(s), f"- Verdict: **{verdict(s)}**", ""]
    if len(trades):
        missed = int((trades["filled"] == False).sum())  # noqa: E712
        lines += [f"- Entries skipped because price ran past the limit: {missed}", ""]
    if len(filled) >= 10:
        lines += ["## Exit reasons", md_table(filled["reason"].value_counts().to_frame("trades")), ""]
        for feat, cuts in [("gap", [0.04, 0.08, 0.15, 0.4]), ("minutes", [0, 15, 45, 91]),
                           ("rvol", [0, 1, 3, 1e9]), ("spy_change", [-1, -0.005, 0.005, 1])]:
            tbl = stats.bucket_table(filled, feat, cuts)
            tbl["win_rate"] = (tbl["win_rate"] * 100).round(1)
            tbl["ev"] = (tbl["ev"] * 100).round(2)
            lines += [f"## By {feat}", md_table(tbl, index=False), ""]
        model = stats.build_ev_model(filled)
        path = stats.save_model(model, "momentum")
        wf = stats.walk_forward(filled, config.MOMENTUM_MIN_EV_PCT)
        lines += ["## Walk-forward test of the EV filter",
                  f"Model built on the older 70% of trades, judged on the newest 30% it never saw "
                  f"(min EV {pct(config.MOMENTUM_MIN_EV_PCT)}).", ""]
        if "note" in wf:
            lines.append(f"- {wf['note']}")
        else:
            lines += ["**All test trades:**", *fmt_summary(wf["test_all"]), "",
                      "**Only trades the filter would take:**", *fmt_summary(wf["test_filtered"]), ""]
        lines += ["", f"EV model saved to `{path.name}` ({model['trades']} trades, {len(model['buckets'])} buckets)."]
    return trades, lines


def report_swing(years: float):
    from research import swing_replay
    trades = swing_replay.run(years=years)
    s = stats.summarize(trades) if len(trades) else {"trades": 0}
    lines = [f"# Swing replay: last {years:g} years, {len(config.TARGET_WATCHLIST)} watchlist stocks", "",
             f"Run {date.today()} · SIP daily data · slippage 0.05% per fill", "",
             "## Result", *fmt_summary(s), f"- Verdict: **{verdict(s)}**", ""]
    if len(trades) >= 10:
        lines += ["## Exit reasons", md_table(trades["reason"].value_counts().to_frame("trades")), ""]
        for feat, cuts in [("rsi", [0, 40, 45, 50, 100]), ("rvol", [0, 1, 1.5, 1e9])]:
            tbl = stats.bucket_table(trades, feat, cuts)
            tbl["win_rate"] = (tbl["win_rate"] * 100).round(1)
            tbl["ev"] = (tbl["ev"] * 100).round(2)
            lines += [f"## By {feat}", md_table(tbl, index=False), ""]
        reg = trades.groupby("regime")["ret"].agg(["size", "mean"]).rename(columns={"size": "trades", "mean": "ev"})
        reg["ev"] = (reg["ev"] * 100).round(2)
        lines += ["## By regime", md_table(reg), ""]
    return trades, lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("strategy", choices=["momentum", "swing"])
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--years", type=float, default=2.0)
    a = ap.parse_args()
    trades, lines = report_momentum(a.days) if a.strategy == "momentum" else report_swing(a.years)
    REPORTS.mkdir(exist_ok=True)
    stem = REPORTS / f"{a.strategy}_{date.today()}"
    trades.to_csv(stem.with_suffix(".csv"), index=False)
    text = "\n".join(lines)
    stem.with_suffix(".md").write_text(text, encoding="utf-8")
    print(text)
    print(f"\nSaved {stem.with_suffix('.md')}")


if __name__ == "__main__":
    pd.set_option("display.width", 160)
    main()
