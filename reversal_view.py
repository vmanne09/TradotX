"""Q1 paper test section (Results tab): the Reversal agent's baskets vs SPY, next to the backtest's prediction."""
import pandas as pd
import streamlit as st

import config
import portfolio_view as pv
import results_view
import reversal
import tips

ET = pv.ET

INTRO_TIP = ("**What this is:** research idea Q1 traded for real on the paper account, exactly as backtested. "
             "Each weekday evening the research run ranks the worst 5-day losers among liquid stocks still above "
             "their 200-day average. The next afternoon after {after} ET the agent buys the top {n} "
             "({frac:.0%} of the account, split evenly) and sells them all {hold} trading days later, then buys the "
             "next basket.\n**No stop-loss**, because the backtest had none. The weekly risk governor still applies, "
             "and new baskets pause if Q1's research edge turns negative.\n**How to judge it:** compare the live "
             "edge per basket with the backtest's. One basket means nothing; 15–20 baskets (3–4 months) start to.")
EDGE_TIP = ("**Live edge:** average basket return minus SPY's return over the same days, from the agent's own "
            "fills. **Backtest:** Q1's held-out edge per 5-day period from the research queue. If live keeps "
            "landing well below the backtest, the backtest was flattered (survivorship bias, fills, costs).")


def _money(x: float) -> str:
    return f"{'+' if x > 0 else '−' if x < 0 else ''}${abs(x):,.2f}"


def _pct(x, digits=2):
    return "—" if x is None or x != x else f"{x * 100:+.{digits}f}%"


def render():
    table = reversal.rows("status != 'cancelled'")
    picks = reversal.load_json(reversal.PICKS_PATH)
    research = reversal.load_json(reversal.QUEUE_PATH)
    q1 = next((i for i in (research or {}).get("ideas", []) if i.get("id") == "Q1"), {})
    backtest_edge = (q1.get("holdout") or {}).get("edge")
    today = pd.Timestamp.now(tz=ET).date()
    ok, why = reversal.gate(picks, research, today, [])  # weekday calendar is close enough for display

    positions = results_view._positions()
    for r in table:
        p = positions.get(r["symbol"])
        r["value_now"] = float(p["market_value"]) if p and r["status"] in ("open", "closing") else None
    bk = reversal.baskets(table)
    active = [r for r in table if r["status"] in reversal.ACTIVE]

    with st.container(border=True):
        st.markdown(
            f'<div class="tx-card-title" style="display:flex;align-items:center">Q1 paper test · short-term reversal'
            f'{tips.tip(INTRO_TIP.format(after=config.REVERSAL_TRADE_AFTER, n=config.REVERSAL_TOP_N, frac=config.REVERSAL_BUDGET_FRACTION, hold=config.REVERSAL_HOLD_SESSIONS), "l")}</div>'
            f'<div class="tx-card-note">Buys {config.REVERSAL_TOP_N} beaten-down stocks in uptrends after '
            f'{config.REVERSAL_TRADE_AFTER} ET, sells them {config.REVERSAL_HOLD_SESSIONS} trading days later. Real paper '
            f'orders, scored against SPY over the same days.</div>', unsafe_allow_html=True)
        if not config.REVERSAL_ENABLED:
            state, tone = "Off (TRADOTX_REVERSAL_ENABLED=false)", pv.MUTED
        elif active:
            state, tone = f"Holding basket from {active[0]['basket']}; sells after {config.REVERSAL_TRADE_AFTER} ET on {active[0]['exit_due']}", pv.GAIN
        elif ok:
            state, tone = f"Next basket buys today after {config.REVERSAL_TRADE_AFTER} ET (market days only)", "#e0a400"
        else:
            state, tone = f"Waiting: {why}", pv.MUTED
        st.markdown(f'<div class="tx-banner"><span class="tx-dot" style="background:{tone}"></span>{state}</div>',
                    unsafe_allow_html=True)

        done = bk[bk["status"] == "closed"] if len(bk) else bk
        live_edge = float(done["edge"].dropna().mean()) if len(done) and done["edge"].notna().any() else None
        cols = st.columns(4)
        cols[0].metric("Baskets finished", f"{len(done)}", border=True)
        cols[1].metric("Beat SPY", "—" if not len(done) else f"{int((done['edge'] > 0).sum())} of {len(done)}", border=True)
        cols[2].metric("Total P&L", _money(float(bk["pnl"].sum()) if len(bk) else 0.0), border=True)
        cols[3].metric("Edge per basket: live", _pct(live_edge), f"backtest {_pct(backtest_edge)}",
                       delta_color="off", border=True, help=EDGE_TIP.replace("**", ""))

        if active:
            cur = pd.DataFrame(active)
            for col in ("fill_price", "qty", "value_now", "r5"):  # empty while orders are still filling
                cur[col] = pd.to_numeric(cur[col], errors="coerce")
            cur["cost"] = (cur["fill_price"] * cur["qty"]).fillna(pd.to_numeric(cur["notional"], errors="coerce"))
            cur["ret"] = cur["value_now"] / cur["cost"] - 1
            st.markdown(f'<div style="font-size:13px;color:{pv.TEXT};margin:6px 0 2px">Current basket</div>',
                        unsafe_allow_html=True)
            st.dataframe(
                         tips.as_text(cur[["symbol", "r5", "status", "cost", "value_now", "ret", "exit_due"]]
                         .assign(r5=lambda d: d["r5"] * 100, ret=lambda d: d["ret"] * 100)
                         .rename(columns={"symbol": "Symbol", "r5": "5-day drop at pick %", "status": "Status",
                                          "cost": "Cost", "value_now": "Value now", "ret": "Return %", "exit_due": "Sell on"}), {"5-day drop at pick %": "{:+.1f}", "Cost": "${:,.2f}", "Value now": "${:,.2f}",
                                        "Return %": "{:+.2f}"}),
                         hide_index=True, width="stretch")
        elif picks and picks.get("picks"):
            names = ", ".join(f"{p['symbol']} {p['r5'] * 100:+.1f}%" for p in picks["picks"][:config.REVERSAL_TOP_N])
            st.markdown(f'<div class="tx-muted" style="margin:6px 0">Next basket candidates (ranked {picks["as_of"]}, '
                        f'5-day change): {names}</div>', unsafe_allow_html=True)
        if len(done):
            st.markdown(f'<div style="display:flex;align-items:center;font-size:13px;color:{pv.TEXT};margin:6px 0 2px">'
                        f'Finished baskets{tips.tip(EDGE_TIP, "l")}</div>', unsafe_allow_html=True)
            st.dataframe(
                         tips.as_text(done.sort_values("basket", ascending=False)
                         .assign(ret=lambda d: d["ret"] * 100, spy=lambda d: d["spy"] * 100, edge=lambda d: d["edge"] * 100)
                         [["basket", "sell_on", "names", "cost", "pnl", "ret", "spy", "edge"]]
                         .rename(columns={"basket": "Bought", "sell_on": "Sold", "names": "Names", "cost": "Cost",
                                          "pnl": "P&L $", "ret": "Return %", "spy": "SPY %", "edge": "Edge %"}), {"Cost": "${:,.2f}", "P&L $": "{:+,.2f}", "Return %": "{:+.2f}",
                                        "SPY %": "{:+.2f}", "Edge %": "{:+.2f}"}),
                         hide_index=True, width="stretch")
