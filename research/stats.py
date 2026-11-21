"""Trade statistics, walk-forward validation and the bucketed expected-value (EV) model.

EV model: trades are grouped into buckets by features known at decision time (e.g. gap size and
minutes since the open). Each bucket's mean return is shrunk toward the overall mean in proportion
to how few trades it has (empirical-Bayes style: weight = n / (n + k)), so thin buckets can't
produce wild estimates. The live bot looks up its setup's bucket and skips trades whose shrunk EV
is below a threshold.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

MODELS = Path(__file__).resolve().parent.parent / "models"

# Bucket edges for momentum features (right-open). Kept coarse on purpose: fewer, fuller buckets.
MOMENTUM_BUCKETS = {
    "gap": [0.04, 0.08, 0.15, 1.0],
    "minutes": [0, 15, 45, 91],
}
SHRINK_K = 25


def summarize(trades: pd.DataFrame, alloc: float = 0.25, n_boot: int = 2000, seed: int = 7) -> dict:
    """Headline stats for filled trades. `ret` is the net return per trade (after costs)."""
    t = trades[trades.get("filled", True) == True] if "filled" in trades else trades  # noqa: E712
    r = t["ret"].to_numpy()
    if len(r) == 0:
        return {"trades": 0}
    wins, losses = r[r > 0], r[r <= 0]
    rng = np.random.default_rng(seed)
    boots = rng.choice(r, size=(n_boot, len(r)), replace=True).mean(axis=1)
    equity = np.cumprod(1 + alloc * r)
    peak = np.maximum.accumulate(equity)
    return {
        "trades": int(len(r)),
        "win_rate": float(len(wins) / len(r)),
        "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0,
        "ev": float(r.mean()),
        "ev_ci90": (float(np.percentile(boots, 5)), float(np.percentile(boots, 95))),
        "prob_ev_positive": float((boots > 0).mean()),
        "profit_factor": float(wins.sum() / -losses.sum()) if losses.sum() < 0 else float("inf"),
        "total_return_at_alloc": float(equity[-1] - 1),
        "max_drawdown_at_alloc": float((equity / peak - 1).min()),
    }


def bucket_key(row, edges=MOMENTUM_BUCKETS) -> str:
    parts = []
    for feat, cuts in edges.items():
        v = row[feat] if isinstance(row, dict) else getattr(row, feat)
        idx = int(np.searchsorted(cuts, v, side="right")) - 1
        idx = min(max(idx, 0), len(cuts) - 2)
        parts.append(f"{feat}:{cuts[idx]}-{cuts[idx + 1]}")
    return "|".join(parts)


def build_ev_model(trades: pd.DataFrame, edges=MOMENTUM_BUCKETS, k: int = SHRINK_K) -> dict:
    t = trades[trades["filled"] == True].copy()  # noqa: E712
    t["bucket"] = [bucket_key(r, edges) for r in t.itertuples(index=False)]
    overall = float(t["ret"].mean()) if len(t) else 0.0
    buckets = {}
    for key, g in t.groupby("bucket"):
        n, mean = len(g), float(g["ret"].mean())
        w = n / (n + k)
        buckets[key] = {"n": n, "raw_ev": mean, "ev": w * mean + (1 - w) * overall,
                        "win_rate": float((g["ret"] > 0).mean())}
    return {"edges": edges, "k": k, "overall_ev": overall, "trades": int(len(t)), "buckets": buckets}


def model_ev(model: dict, features: dict) -> tuple[float, int]:
    """(shrunk EV, bucket sample size) for a setup; unseen buckets fall back to the overall mean."""
    b = model["buckets"].get(bucket_key(features, model["edges"]))
    return (b["ev"], b["n"]) if b else (model["overall_ev"], 0)


def walk_forward(trades: pd.DataFrame, min_ev: float, split: float = 0.7, edges=MOMENTUM_BUCKETS) -> dict:
    """Build the model on the earliest `split` of trades, judge the filter only on later trades."""
    t = trades[trades["filled"] == True].sort_values("entry_time" if "entry_time" in trades else "date")  # noqa: E712
    cut = int(len(t) * split)
    train, test = t.iloc[:cut], t.iloc[cut:]
    if len(train) < 30 or len(test) < 10:
        return {"note": "not enough trades for a walk-forward test"}
    model = build_ev_model(train, edges)
    keep = test[[model_ev(model, r._asdict())[0] >= min_ev for r in test.itertuples(index=False)]]
    return {
        "train_trades": len(train), "test_trades": len(test),
        "test_all": summarize(test), "test_filtered": summarize(keep) if len(keep) else {"trades": 0},
        "train_period": (str(train.iloc[0].get("date")), str(train.iloc[-1].get("date"))),
        "test_period": (str(test.iloc[0].get("date")), str(test.iloc[-1].get("date"))),
    }


def bucket_table(trades: pd.DataFrame, feature: str, cuts) -> pd.DataFrame:
    t = trades[trades["filled"] == True].copy()  # noqa: E712
    t["bucket"] = pd.cut(t[feature], cuts, right=False)
    g = t.groupby("bucket", observed=True)["ret"]
    return pd.DataFrame({"trades": g.size(), "win_rate": g.apply(lambda s: (s > 0).mean()),
                         "ev": g.mean()}).reset_index()


def save_model(model: dict, name: str) -> Path:
    MODELS.mkdir(exist_ok=True)
    path = MODELS / f"{name}_ev.json"
    path.write_text(json.dumps(model, indent=2, default=str))
    return path
