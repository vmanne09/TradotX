"""Probe trades section (Results tab): small real paper trades the bot lets through while Swing or
Momentum is blocked, today's progress against the 1% goal, and how probes did against the block's
prediction."""
import pandas as pd
import streamlit as st

import config
import portfolio_view as pv
import probes
import results_view
import tips

ET = pv.ET

INTRO_TIP = ("**What probes are:** Swing is paused by the market-stress guard and Momentum by the EV filter, "
             "because the evidence says their trades lose money right now. Probes test that with real paper "
             "orders: when a setup passes every other rule, up to one per agent per day goes through anyway, "
             "small and tagged.\n**Daily rules:** probes stop for the day at the goal or the loss cap. The weekly "
             "risk governor still applies.\n**Read it as:** if probes keep losing, the block is right; if they "
             "keep winning, the block may be too strict.")
GOAL_TIP = ("P&L of probes opened today: realized on what was sold plus unrealized on what is still held. "
            "No new probes once it reaches the goal or the loss cap; open probes still run to their own "
            "stop or target.")
EXPECTED_TIP = ("**Expected:** what the block predicted for that trade. For Momentum it's the EV model's average "
                "return for that setup type (negative is why it was blocked). Swing's stress guard has no "
                "numeric prediction.\n**Actual vs expected:** a persistent gap tells you the model or the guard "
                "is miscalibrated.")


def _money(x: float) -> str:
    return f"{'+' if x > 0 else '−' if x < 0 else ''}${abs(x):,.2f}"


def _equity() -> float:
    try:
        return float(pv._trading().get("/account")["equity"])
    except Exception:
        return config.BASE_CAPITAL


def _table() -> pd.DataFrame:
    rows = probes.rows()
    if not rows:
        return pd.DataFrame()
    try:
        orders = results_view._filled_orders()
    except Exception:
        orders = pd.DataFrame(columns=["id", "symbol", "side", "qty", "price", "time", "crypto"])
    return probes.pnl_for(rows, orders, results_view._positions())


def _meter(pnl: float, goal: float, cap: float) -> str:
    """A bar from the loss cap (left) to the goal (right) with today's P&L marked."""
    span = goal + cap
    pos = min(1.0, max(0.0, (pnl + cap) / span)) if span else 0.5
    zero = cap / span if span else 0.5
    color = pv.GAIN if pnl > 0 else pv.LOSS if pnl < 0 else pv.MUTED
    lo, hi = sorted((zero, pos))
    return (f'<div style="position:relative;height:10px;border-radius:99px;background:{pv.GRID};margin:10px 0 4px">'
            f'<div style="position:absolute;left:{lo * 100:.1f}%;width:{(hi - lo) * 100:.1f}%;top:0;bottom:0;'
            f'background:{color};border-radius:99px"></div>'
            f'<div style="position:absolute;left:{zero * 100:.1f}%;top:-3px;bottom:-3px;width:2px;background:{pv.MUTED}"></div></div>'
            f'<div style="display:flex;justify-content:space-between;font-size:11px;color:{pv.MUTED}">'
            f'<span>Loss cap {_money(-cap)}</span><span>$0</span><span>Goal {_money(goal)}</span></div>')


def render():
    equity = _equity()
    goal, cap = equity * config.PROBE_DAILY_GOAL_PCT, equity * config.PROBE_DAILY_LOSS_PCT
    table = _table()
    today = pd.Timestamp.now(tz=ET).date().isoformat()
    pnl = probes.today_pnl(table, today)
    todays = table[table["entry_date"] == today] if len(table) else table
    used = {s: int((todays["strategy"] == s).sum()) if len(todays) else 0 for s in probes.STRATEGIES}

    if not config.PROBES_ENABLED:
        state, tone = "Probes are off (TRADOTX_PROBES_ENABLED=false)", pv.MUTED
    elif pnl >= goal:
        state, tone = "Goal reached: no more probes today", pv.GAIN
    elif pnl <= -cap:
        state, tone = "Loss cap hit: no more probes today", pv.LOSS
    elif all(used[s] >= config.PROBE_MAX_PER_DAY for s in probes.STRATEGIES):
        state, tone = "Both probes used today", pv.MUTED
    else:
        state, tone = "Watching for a blocked setup to probe", "#ff9f1c"

    with st.container(border=True):
        st.markdown(
            f'<div class="tx-card-title" style="display:flex;align-items:center">Probe trades · live paper'
            f'{tips.tip(INTRO_TIP, "l")}</div>'
            f'<div class="tx-card-note">Small real paper trades let through while Swing or Momentum is blocked. '
            f'Daily goal +{config.PROBE_DAILY_GOAL_PCT:.0%} ({_money(goal)}), loss cap '
            f'−{config.PROBE_DAILY_LOSS_PCT:.1%} ({_money(-cap)}), about {_money(probes.budget(equity))} per probe, '
            f'{config.PROBE_MAX_PER_DAY} per agent per day.</div>', unsafe_allow_html=True)
        left, right = st.columns([1.3, 1])
        with left:
            st.markdown(
                f'<div style="display:flex;align-items:center;font-size:13px;color:{pv.TEXT}">Today'
                f'{tips.tip(GOAL_TIP, "l")}</div>'
                f'<div style="font-size:26px;font-weight:600;color:{pv.TEXT};font-variant-numeric:tabular-nums">'
                f'{_money(pnl)} <span style="font-size:13px;font-weight:400;color:{pv.MUTED}">of {_money(goal)} goal'
                f'</span></div>{_meter(pnl, goal, cap)}', unsafe_allow_html=True)
        with right:
            chips = "".join(
                f'<div style="display:flex;justify-content:space-between;padding:4px 0;font-size:13px;color:{pv.TEXT}">'
                f'<span>{probes.LABELS[s]} probe</span><span style="color:{pv.MUTED}">{used[s]} of '
                f'{config.PROBE_MAX_PER_DAY} used</span></div>' for s in probes.STRATEGIES)
            st.markdown(
                f'<div class="tx-banner" style="margin-top:0"><span class="tx-dot" style="background:{tone}"></span>'
                f'{state}</div>{chips}', unsafe_allow_html=True)

        if table.empty:
            st.markdown("<div class='tx-empty'>No probes yet. The first one goes through when a blocked agent finds "
                        "a setup that passes all its other rules: Momentum between 9:32 and 11:00 ET, Swing on its "
                        "regular checks.</div>", unsafe_allow_html=True)
            return

        done = table[table["status"] != "pending"]
        closed = table[table["status"] == "closed"]
        wins = float((closed["pnl"] > 0).mean()) if len(closed) else float("nan")
        mom = done[(done["strategy"] == "momentum") & done["expected_ret"].notna()]
        cols = st.columns(4)
        cols[0].metric("Probes", f"{len(table)}", f"{int((table['status'] == 'open').sum())} open",
                       delta_color="off", border=True)
        cols[1].metric("Win rate", "—" if wins != wins else f"{wins:.0%}",
                       f"{len(closed)} finished" if len(closed) else "none finished yet", delta_color="off", border=True)
        cols[2].metric("Total P&L", _money(float(table["pnl"].sum())), border=True)
        cols[3].metric("Momentum: actual vs expected",
                       "—" if mom.empty else f"{mom['ret'].mean() * 100:+.2f}%",
                       None if mom.empty else f"expected {mom['expected_ret'].mean() * 100:+.2f}%",
                       delta_color="off", border=True, help="Average return per momentum probe vs the EV "
                       "model's prediction for the same setups.")
        view = table.sort_values("id", ascending=False).assign(
            Agent=lambda d: d["strategy"].map(probes.LABELS),
            exit=lambda d: pd.to_numeric(d["exit"], errors="coerce"),
            ret_pct=lambda d: d["ret"] * 100,
            exp_pct=lambda d: d["expected_ret"].astype(float) * 100)
        st.markdown(f'<div style="display:flex;align-items:center;font-size:13px;color:{pv.TEXT};margin:6px 0 2px">'
                    f'Every probe{tips.tip(EXPECTED_TIP, "l")}</div>', unsafe_allow_html=True)
        st.dataframe(
            tips.as_text(view[["entry_date", "Agent", "symbol", "blocked_by", "qty", "entry", "exit", "status", "pnl", "ret_pct",
                  "exp_pct"]]
            .rename(columns={"entry_date": "Date", "symbol": "Symbol", "blocked_by": "Blocked by", "qty": "Shares",
                             "entry": "Buy", "exit": "Sell", "status": "Status", "pnl": "P&L $",
                             "ret_pct": "Return %", "exp_pct": "Expected %"}), {"Shares": "{:g}", "Buy": "${:,.2f}", "Sell": "${:,.2f}", "P&L $": "{:+,.2f}",
                           "Return %": "{:+.2f}", "Expected %": "{:+.2f}"}),
            hide_index=True, width="stretch")
