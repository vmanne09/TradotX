"""Compare a fixed set of momentum rule variants without fooling ourselves.

    python -m research.variants --days 120

Protocol (decided before looking at results):
  1. Replay every variant over the same days.
  2. Split the days by date: the older 70% is "selection", the newest 30% is "holdout".
  3. Pick the variant with the best selection-period EV (minimum 40 trades there).
  4. Judge only that variant on the holdout. Its holdout numbers are the honest estimate; the
     selection numbers are inflated by the act of choosing.
Writes reports/momentum_variants_<date>.md and, if the chosen variant has a positive holdout edge,
models/momentum_variant.json describing it (nothing is switched on automatically).
"""
import argparse
import json
from datetime import date

from research import stats
from research.momentum_replay import Params, run_variants
from research.run import REPORTS, fmt_summary, md_table, pct, verdict
from research.stats import MODELS

ATR_STOPS = dict(stop_mode="atr", stop_atr_mult=0.6, target_r=2.0, breakeven_r=1.0)

VARIANTS = {
    "V0 live rules": Params(),
    "V1 start 09:45": Params(entry_start="09:45"),
    "V2 ATR stops, 2R target": Params(**ATR_STOPS),
    "V3 gap capped at 15%": Params(max_gap=0.15),
    "V4 only when SPY is up": Params(spy_min=0.0),
    "V5 15-min range breakout + ATR stops": Params(orb_minutes=15, **ATR_STOPS),
    "V6 V1+V2+V3+V4": Params(entry_start="09:45", max_gap=0.15, spy_min=0.0, **ATR_STOPS),
    "V7 V5+V3+V4": Params(orb_minutes=15, max_gap=0.15, spy_min=0.0, **ATR_STOPS),
}
MIN_SELECTION_TRADES = 40


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=120)
    a = ap.parse_args()
    results = run_variants(VARIANTS, days=a.days)

    all_days = sorted({d for t in results.values() if len(t) for d in t["date"]})
    cut_day = all_days[int(len(all_days) * 0.7)]
    rows, split = [], {}
    for name, t in results.items():
        f = t[t["filled"] == True] if len(t) else t  # noqa: E712
        sel, hold = (f[f["date"] < cut_day], f[f["date"] >= cut_day]) if len(f) else (f, f)
        split[name] = (sel, hold)
        s_sel = stats.summarize(sel) if len(sel) else {"trades": 0}
        rows.append({"variant": name, "sel_trades": s_sel.get("trades", 0),
                     "sel_win%": round(s_sel.get("win_rate", 0) * 100, 1),
                     "sel_ev%": round(s_sel.get("ev", 0) * 100, 2),
                     "sel_P(ev>0)": f"{s_sel.get('prob_ev_positive', 0) * 100:.0f}%"})

    eligible = [r for r in rows if r["sel_trades"] >= MIN_SELECTION_TRADES]
    chosen = max(eligible, key=lambda r: r["sel_ev%"])["variant"] if eligible else None

    import pandas as pd
    table = pd.DataFrame(rows)
    lines = [f"# Momentum rule variants: last {a.days} trading days", "",
             f"Run {date.today()} · selection = days before {cut_day}, holdout = {cut_day} onward · "
             "costs: half-spread 0.05% + slippage 0.05% per fill", "",
             "## Selection period (used to choose)", md_table(table, index=False), ""]
    if not chosen:
        lines.append("No variant had enough selection-period trades to choose from.")
    else:
        sel, hold = split[chosen]
        s_hold = stats.summarize(hold) if len(hold) else {"trades": 0}
        base_hold = split["V0 live rules"][1]
        s_base = stats.summarize(base_hold) if len(base_hold) else {"trades": 0}
        lines += [f"## Chosen on the selection period: **{chosen}**", "",
                  "### Holdout (never used for choosing): chosen variant", *fmt_summary(s_hold),
                  f"- Verdict: **{verdict(s_hold)}**", "",
                  "### Holdout: current live rules, for comparison", *fmt_summary(s_base), ""]
        if len(hold) >= 10:
            lines += ["### Holdout exit reasons (chosen)",
                      md_table(hold["reason"].value_counts().to_frame("trades")), ""]
        if s_hold.get("trades", 0) >= 20 and s_hold["ev"] > 0:
            MODELS.mkdir(exist_ok=True)
            spec = {"variant": chosen, "params": VARIANTS[chosen].__dict__, "holdout": s_hold,
                    "selection_cutoff": str(cut_day), "days": a.days}
            (MODELS / "momentum_variant.json").write_text(json.dumps(spec, indent=2, default=str))
            lines.append("Saved `models/momentum_variant.json` (not switched on automatically).")
    REPORTS.mkdir(exist_ok=True)
    path = REPORTS / f"momentum_variants_{date.today()}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    for name, t in results.items():
        t.to_csv(REPORTS / f"variant_{name.split()[0]}_{date.today()}.csv", index=False)
    print("\n".join(lines))
    print(f"\nSaved {path}")


if __name__ == "__main__":
    main()
