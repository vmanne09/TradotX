"""Results tab: the session simulator. What would the momentum rules have made today, session by session?

Reads what session_sim stored after each close; nothing here touches the Alpaca paper account.
"""
import altair as alt
import pandas as pd
import streamlit as st

import config
import portfolio_view as pv
import probe_view
import research_view
import reversal_view
import results_view
import session_sim
import tiles
import tips
from tiles import Tile

ET = pv.ET


def _money(x: float) -> str:
    return f"{'+' if x > 0 else '−' if x < 0 else ''}${abs(x):,.2f}"


def _run_now(label: str):
    if st.button(label, type="secondary"):
        with st.spinner("Replaying 1-minute bars for every session (first run can take a few minutes)…"):
            try:
                added = session_sim.run(log=lambda m: None)
                st.success(f"Simulated {added} new day(s)." if added else "Already up to date.")
            except Exception as exc:
                st.error(f"Simulation failed: {exc}")
        st.rerun()


def _daily_chart(day_rows: pd.DataFrame, trade_rows: pd.DataFrame):
    per = (trade_rows.pivot_table(index="day", columns="session", values="pnl", aggfunc="sum")
           if len(trade_rows) else pd.DataFrame())
    data = day_rows[["day", "pnl", "trades"]].copy()
    for key, name, *_ in session_sim.SESSIONS:
        data[name] = data["day"].map(per[key] if key in per else {}).fillna(0.0)
    data["date"] = pd.to_datetime(data["day"])
    data["direction"] = data["pnl"].map(lambda v: "Gain" if v >= 0 else "Loss")
    span = max(1.0, data["pnl"].abs().max()) * 1.15
    tips = [alt.Tooltip("date:T", title="Day", format="%a %b %d"),
            alt.Tooltip("pnl:Q", title="4 sessions", format="+$,.2f"), alt.Tooltip("trades:Q", title="Trades")]
    tips += [alt.Tooltip(f"{n}:Q", format="+$,.2f") for _, n, *_ in session_sim.SESSIONS]
    bars = alt.Chart(data).mark_bar(cornerRadiusEnd=4, width={"band": 0.6}).encode(
        x=alt.X("date:T", title=None, axis=alt.Axis(format="%b %d", labelAngle=0, tickCount=8)),
        y=alt.Y("pnl:Q", title=None, scale=alt.Scale(domain=[-span, span]), axis=alt.Axis(format="+$,.0f")),
        color=alt.Color("direction:N", scale=alt.Scale(domain=["Gain", "Loss"], range=[pv.GAIN, pv.LOSS]),
                        legend=None),
        tooltip=tips)
    zero = alt.Chart(pd.DataFrame({"z": [0]})).mark_rule(color=pv.MUTED).encode(y="z:Q")
    return pv._finish(alt.layer(zero, bars), 220)


TILE_CSS = f"""
<style>
.sim-tiles {{ display:flex; flex-wrap:wrap; gap:10px; margin:6px 0 12px; }}
.sim-tile {{ flex:1 1 130px; border:1px solid {pv.GRID}; border-radius:8px; padding:10px 12px; }}
.sim-tile.total {{ flex:1.3 1 160px; }}
.sim-tile .lbl {{ font-size:13px; color:{pv.TEXT}; }}
.sim-tile .sub {{ font-size:11px; color:{pv.MUTED}; }}
.sim-tile .val {{ font-size:24px; font-weight:600; color:{pv.TEXT}; margin-top:4px; font-variant-numeric:tabular-nums; }}
.sim-tile .val i {{ display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:7px; vertical-align:middle; }}
</style>
"""


def _tiles_html(tiles) -> str:
    out = []
    for i, (name, when, pnl, n) in enumerate(tiles):
        color = pv.GAIN if pnl > 0 else pv.LOSS if pnl < 0 else pv.MUTED
        out.append(f"<div class='sim-tile{' total' if i == 0 else ''}'><div class='lbl'>{name}</div>"
                   f"<div class='sub'>{when} · {n} trade{'s' if n != 1 else ''}</div>"
                   f"<div class='val'><i style='background:{color}'></i>{_money(pnl)}</div></div>")
    return TILE_CSS + f"<div class='sim-tiles'>{''.join(out)}</div>"


def _render_summary(card: pd.DataFrame):
    windows = {n: f"{a}–{b}" for _, n, a, b in session_sim.SESSIONS}
    view = card.assign(**{"Window (ET)": card["Session"].map(windows).fillna("all day"),
                          "Win rate": card["Win rate"] * 100})
    view = view[["Session", "Window (ET)", "Trades", "Win rate", "Total $", "Avg $ per day", "Green days", "Days",
                 "Best day", "Worst day"]].rename(columns={"Win rate": "Win rate %"})
    sign = tips.sign_color(pv.GAIN, pv.LOSS)
    st.dataframe(tips.sortable(view, {
        "Trades": "{:.0f}", "Win rate %": "{:.0f}", "Total $": "{:+,.2f}", "Avg $ per day": "{:+,.2f}",
        "Green days": "{:.0f}", "Days": "{:.0f}", "Best day": "{:+,.2f}", "Worst day": "{:+,.2f}"},
        colors={"Total $": sign, "Avg $ per day": sign},
        bold_rows=lambda r: r["Session"] == "4 sessions"),
        hide_index=True, width="stretch", key="sim_summary_table")


def render():
    st.markdown(results_view.CSS, unsafe_allow_html=True)
    day_rows, all_trades = session_sim.days(), session_sim.trades()
    tiles.board("results", [
        Tile("probes", "Probe trades · live paper", probe_view.render),  # today's progress: the actionable part
        Tile("reversal", "Q1 paper test · short-term reversal", reversal_view.render),
        Tile("sim_day", "Session simulator · one day", lambda: _sim_day(day_rows, all_trades)),
        Tile("sim_days", "Session simulator · recent days", lambda: _sim_days(day_rows, all_trades),
             show=not day_rows.empty),
        Tile("research", "Research queue", research_view.render),
    ])


def _sim_note() -> str:
    per_trade = config.SIM_EQUITY * config.MOMENTUM_BUDGET_FRACTION
    return (f"What-if only: no orders, no paper money. After each close the bot replays the day's real 1-minute "
            f"bars through the momentum rules in four separate sessions, each with a simulated "
            f"${config.SIM_EQUITY:,.0f} account, about ${per_trade:,.0f} per trade, whole shares, costs included, "
            f"everything sold by {config.MOMENTUM_FLATTEN_AT} ET.")


def _sim_day(day_rows, all_trades):
    note = _sim_note()
    if day_rows.empty:
        with st.container(border=True):
            pv._card_title("Session simulator", note)
            st.markdown("<div class='tx-empty'>No simulated days yet. The bot fills this in after each close "
                        "(about 4:20 PM ET), or run it now for the last "
                        f"{config.SIM_LOOKBACK_DAYS} trading days.</div>", unsafe_allow_html=True)
            _run_now("Run the simulator now")
        return

    labels = {d: pd.Timestamp(d).strftime("%a %b %d, %Y") for d in day_rows["day"]}
    choices = list(reversed(day_rows["day"].tolist()))
    with st.container(border=True):
        pv._card_title("Session simulator · one day", note)
        pick = st.selectbox("Day", choices, format_func=labels.get, label_visibility="collapsed")
        day_trades = all_trades[all_trades["day"] == pick] if len(all_trades) else all_trades
        total = float(day_trades["pnl"].sum()) if len(day_trades) else 0.0
        tiles = [("All 4 sessions", "whole day", total, len(day_trades))]
        for key, name, a, b in session_sim.SESSIONS:
            g = day_trades[day_trades["session"] == key] if len(day_trades) else day_trades
            tiles.append((name, f"{a}–{b} ET", float(g["pnl"].sum()) if len(g) else 0.0, len(g)))
        st.markdown(_tiles_html(tiles), unsafe_allow_html=True)
        if day_trades.empty:
            st.markdown("<div class='tx-empty'>No stock met the momentum rules in any session that day, "
                        "so the simulated result is $0.</div>", unsafe_allow_html=True)
        else:
            view = day_trades.assign(
                Session=day_trades["session"].map(session_sim.NAMES),
                Bought=pd.to_datetime(day_trades["entry_time"], utc=True).dt.tz_convert(ET).dt.strftime("%H:%M"),
                Sold=pd.to_datetime(day_trades["exit_time"], utc=True).dt.tz_convert(ET).dt.strftime("%H:%M"),
                Why=day_trades["reason"].str.capitalize(), ret_pct=day_trades["ret"] * 100,
                gap_pct=day_trades["gap"] * 100)
            st.dataframe(
                view[["Session", "symbol", "gap_pct", "Bought", "entry", "Sold", "exit", "Why", "shares", "pnl",
                      "ret_pct"]]
                .rename(columns={"symbol": "Symbol", "gap_pct": "Up at entry %", "entry": "Buy", "exit": "Sell",
                                 "shares": "Shares", "pnl": "P&L $", "ret_pct": "Return %"})
                .style.format({"Up at entry %": "{:+.1f}", "Buy": "${:,.2f}", "Sell": "${:,.2f}",
                               "P&L $": "{:+,.2f}", "Return %": "{:+.2f}"}),
                hide_index=True, width="stretch")


def _sim_days(day_rows, all_trades):
    labels = {d: pd.Timestamp(d).strftime("%a %b %d, %Y") for d in day_rows["day"]}
    with st.container(border=True):
        first, last = labels[day_rows["day"].iloc[0]], labels[day_rows["day"].iloc[-1]]
        pv._card_title(f"Last {len(day_rows)} trading days",
                       f"{first} to {last} · each bar is what all four sessions together would have made that day; "
                       f"hover for the per-session split")
        st.altair_chart(_daily_chart(day_rows, all_trades), width="stretch")
        _render_summary(session_sim.summary(all_trades, day_rows))
        st.caption("Replays use today's listed stocks, so names delisted since are missing; treat results as "
                   "slightly optimistic. The live EV filter is not applied here.")
        _run_now("Fill in missing days")
