"""Performance Analyst: honest scorecards for backtests and live days."""
from __future__ import annotations

from typing import Dict, List

import numpy as np
import pandas as pd


def scorecard(trades: List[dict], daily_equity: List[dict], start_capital: float, daily_goal_pct: float) -> Dict:
    eq = pd.DataFrame(daily_equity)
    out: Dict = {"start_capital": start_capital, "days": len(eq), "trades": len(trades)}
    if eq.empty:
        return out
    eq["ret"] = eq["end_equity"] / eq["start_equity"] - 1.0
    end = float(eq["end_equity"].iloc[-1])
    curve = eq["end_equity"]
    dd = (curve / curve.cummax() - 1.0).min()
    out.update({
        "end_equity": round(end, 2),
        "total_return_pct": round((end / start_capital - 1) * 100, 2),
        "avg_daily_return_pct": round(eq["ret"].mean() * 100, 3),
        "best_day_pct": round(eq["ret"].max() * 100, 2),
        "worst_day_pct": round(eq["ret"].min() * 100, 2),
        "goal_days": int((eq["ret"] >= daily_goal_pct - 1e-9).sum()),
        "goal_hit_rate_pct": round((eq["ret"] >= daily_goal_pct - 1e-9).mean() * 100, 1),
        "losing_days": int((eq["ret"] < 0).sum()),
        "flat_days": int((eq["ret"].abs() < 1e-9).sum()),
        "max_drawdown_pct": round(float(min(dd, 0.0)) * 100, 2),
        "sharpe_daily_annualized": round(float(eq["ret"].mean() / eq["ret"].std() * np.sqrt(252)), 2)
        if eq["ret"].std() > 0 else 0.0,
    })
    if trades:
        t = pd.DataFrame(trades)
        wins, losses = t[t["pnl"] > 0], t[t["pnl"] <= 0]
        gross_loss = -losses["pnl"].sum()
        out.update({
            "win_rate_pct": round(len(wins) / len(t) * 100, 1),
            "profit_factor": round(wins["pnl"].sum() / gross_loss, 2) if gross_loss > 0 else float("inf"),
            "avg_win": round(wins["pnl"].mean(), 2) if len(wins) else 0.0,
            "avg_loss": round(losses["pnl"].mean(), 2) if len(losses) else 0.0,
            "exit_reasons": t["reason"].value_counts().to_dict(),
        })
    return out


def print_scorecard(card: Dict) -> None:
    print("\n================ TRADOTX FIRM SCORECARD ================")
    for k, v in card.items():
        print(f"  {k:<26} {v}")
    print("=========================================================")
    if card.get("days"):
        print("  Reminder: judge the firm on drawdown, profit factor and consistency,")
        print("  not on how often it hit the 5% stretch goal.\n")
