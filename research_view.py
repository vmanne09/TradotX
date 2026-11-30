"""Research queue section (Results tab): every strategy idea, scored the same honest way against SPY."""
import altair as alt
import pandas as pd
import streamlit as st

import portfolio_view as pv
import tips
from research import queue

TONE = {"good": "#0ca30c", "warn": "#e0a400", "bad": pv.LOSS, "neutral": pv.MUTED}

METHOD_TIP = ("**How every idea is tested, identically:** the ~800 most liquid US stocks, 5 years of daily "
              "prices. On each rebalance day the idea picks its top 10 (or, for timing ideas, SPY or cash), buys at "
              "the next day's close, holds for its holding period, then picks again. 0.2% cost per round trip. SPY "
              "is bought and held over exactly the same periods.\n**No tuning:** rules are fixed in advance. The "
              "older 60% of periods is development, the newest 40% is the holdout the verdict uses.\n"
              "**Verdicts:** Beats SPY = the holdout edge's 90% range is above zero and development agreed. "
              "Promising = positive but could be luck. Even Beats SPY only earns a paper test.")
COLS_TIP = ("Click any column header to sort.\n**Idea / SPY per year:** compound yearly return of the idea on "
            "the holdout vs SPY over the same periods.\n**Beat SPY:** share of holding periods the idea did better "
            "than SPY.\n**Edge:** average return minus SPY's per holding period; **Edge low / high** is its 90% "
            "range. If the range includes 0, the edge could be luck.\n**Dev edge:** the same figure on the older, development "
            "periods; a big gap between the two means the edge isn't stable.")
BIAS_TIP = ("**Survivorship bias:** the data only has stocks listed today. Companies that crashed and delisted are "
            "missing, which flatters ideas that buy beaten-down stocks most. Read small edges as zero.")


def _pct(x, signed=True, digits=1):
    if x is None or x != x:
        return "—"
    return f"{x * 100:+.{digits}f}%" if signed else f"{x * 100:.0f}%"


def _num(x, scale=100.0):
    return None if x is None or x != x else x * scale


def _render_table(ideas: list[dict]):
    rows, tone_of = [], {}
    for i in ideas:
        h, d = i.get("holdout") or {}, i.get("dev") or {}
        lo, hi = (h.get("edge_ci") or [None, None])
        verdict = i.get("verdict", i.get("status"))
        tone_of[verdict] = TONE.get(i.get("tone"), pv.MUTED)
        rows.append({"Idea": f"{i['id']} {i['name']}", "Family": i["family"], "Hold (days)": i["hold"],
                     "Verdict": verdict, "Idea / yr %": _num(h.get("ann_ret")), "SPY / yr %": _num(h.get("ann_spy")),
                     "Beat SPY %": _num(h.get("beat_rate")), "Edge %": _num(h.get("edge")),
                     "Edge low %": _num(lo), "Edge high %": _num(hi), "Dev edge %": _num(d.get("edge"))})
    sign = tips.sign_color(pv.GAIN, pv.LOSS)
    st.dataframe(tips.sortable(pd.DataFrame(rows), {
        "Hold (days)": "{:.0f}", "Idea / yr %": "{:+.1f}", "SPY / yr %": "{:+.1f}", "Beat SPY %": "{:.0f}",
        "Edge %": "{:+.2f}", "Edge low %": "{:+.2f}", "Edge high %": "{:+.2f}", "Dev edge %": "{:+.2f}"},
        colors={"Verdict": lambda v: tone_of.get(v, ""), "Edge %": sign, "Dev edge %": sign}),
        hide_index=True, width="stretch", key="research_table")


def _curve_chart(idea: dict):
    c = pd.DataFrame(idea["curve"])
    c["date"] = pd.to_datetime(c["date"])
    long = pd.concat([pd.DataFrame({"date": c["date"], "Series": idea["id"] + " idea", "Value": c["strat"]}),
                      pd.DataFrame({"date": c["date"], "Series": "SPY", "Value": c["spy"]})])
    color = alt.Color("Series:N", scale=alt.Scale(domain=[idea["id"] + " idea", "SPY"], range=[pv.PORTFOLIO, pv.BENCH]),
                      legend=alt.Legend(orient="top", title=None, labelColor=pv.TEXT, symbolType="stroke"))
    base = alt.Chart(pd.DataFrame({"y": [1000]})).mark_rule(color=pv.MID, strokeDash=[4, 4]).encode(y="y:Q")
    lines = alt.Chart(long).mark_line(strokeWidth=2).encode(
        x=alt.X("date:T", title=None, axis=alt.Axis(format="%b %Y", labelAngle=0, tickCount=6)),
        y=alt.Y("Value:Q", title=None, scale=alt.Scale(zero=False), axis=alt.Axis(format="$,.0f")),
        color=color, tooltip=[alt.Tooltip("date:T", format="%b %d, %Y"), "Series:N",
                              alt.Tooltip("Value:Q", format="$,.0f")])
    return pv._finish(alt.layer(base, lines), 240)


def _run_now(label: str):
    if st.button(label, key="research_run"):
        with st.spinner("Re-scoring every idea (about a minute; first run of the day downloads prices)…"):
            try:
                queue.run(log=lambda m: None)
            except Exception as exc:
                st.error(f"Research queue failed: {exc}")
        st.rerun()


def render():
    res = queue.load()
    with st.container(border=True):
        st.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">Research queue · ideas vs SPY'
                    f'{tips.tip(METHOD_TIP, "l")}</div>', unsafe_allow_html=True)
        if not res:
            st.markdown("<div class='tx-empty'>Not run yet. The bot re-scores every idea each weekday evening "
                        "after 6 PM ET, or run it now.</div>", unsafe_allow_html=True)
            _run_now("Run the research queue now")
            return
        ready = [i for i in res["ideas"] if i.get("status") == "done"]
        backlog = [i for i in res["ideas"] if i.get("status") == "backlog"]
        failed = [i for i in res["ideas"] if i.get("status") == "failed"]
        wins = [i["id"] for i in ready if i.get("verdict") == "Beats SPY"]
        st.markdown(
            f'<div class="tx-card-note">{len(ready)} ideas tested on {res["universe"]} stocks, {res["first_day"]} to '
            f'{res["as_of"]} · buy next day\'s close · {res["cost"] * 100:.1f}% costs · refreshed '
            f'{res["generated"][:16].replace("T", " ")}</div>'
            f'<div class="tx-banner"><span class="tx-dot" style="background:{TONE["good"] if wins else pv.MUTED}">'
            f'</span>{"Beating SPY on held-out data: " + ", ".join(wins) + ". Worth a paper test, not proof." if wins else "No idea beats SPY on held-out data yet."}'
            f'</div>', unsafe_allow_html=True)
        st.markdown(f'<div style="display:flex;align-items:center;font-size:13px;color:{pv.TEXT};margin:4px 0 2px">'
                    f'Holdout results{tips.tip(COLS_TIP, "l")}</div>', unsafe_allow_html=True)
        _render_table(ready)
        for i in failed:
            st.warning(f"{i['id']} {i['name']} failed: {i.get('error')}")

        if ready:
            pick = st.selectbox("Idea", [i["id"] for i in ready], format_func=lambda k: next(
                f"{i['id']} · {i['name']}" for i in ready if i["id"] == k), key="research_pick",
                label_visibility="collapsed")
            idea = next(i for i in ready if i["id"] == pick)
            left, right = st.columns([3, 2])
            with left:
                st.altair_chart(_curve_chart(idea), width="stretch")
                st.caption(f"\\$1,000 in the idea vs \\$1,000 in SPY over the holdout periods "
                           f"({idea['holdout'].get('start')} to {idea['holdout'].get('end')}).")
            with right:
                years = idea["holdout"].get("years", {}) | {}
                all_years = {**(idea.get("dev") or {}).get("years", {}), **years}
                chips = "".join(
                    f'<span style="display:inline-block;margin:2px 4px 2px 0;padding:2px 8px;border-radius:99px;'
                    f'border:1px solid {pv.GRID};font-size:12px;color:{pv.TEXT}"><span class="tx-dot" style="background:'
                    f'{pv.GAIN if v > 0 else pv.LOSS}"></span>{y} {v * 100:+.2f}%</span>'
                    for y, v in sorted(all_years.items()))
                st.markdown(
                    f'<div style="font-size:13px;color:{pv.TEXT};line-height:1.55"><b style="font-weight:600">'
                    f'Hypothesis:</b> {idea["hypothesis"]}</div>'
                    f'<div class="tx-muted" style="margin:4px 0 10px">Source: {idea["source"]}</div>'
                    f'<div style="font-size:12px;color:{pv.MUTED};margin-bottom:2px">Edge vs SPY per period, by year</div>'
                    f'{chips}<div class="tx-muted" style="margin-top:8px">Max drawdown on holdout: idea '
                    f'{_pct(idea["holdout"].get("maxdd"))}, SPY {_pct(idea["holdout"].get("spy_maxdd"))}</div>',
                    unsafe_allow_html=True)

        if backlog:
            items = "".join(f'<li><b style="font-weight:600">{i["id"]} {i["name"]}</b> '
                            f'<span class="tx-muted">· needs {i["needs"]}</span></li>' for i in backlog)
            st.markdown(f'<div style="font-size:13px;color:{pv.TEXT};margin-top:10px">Backlog: ideas waiting on data'
                        f'<ul style="margin:4px 0 0 18px;padding:0">{items}</ul></div>', unsafe_allow_html=True)
        st.markdown(f'<div style="display:flex;align-items:center;font-size:12px;color:{pv.MUTED};margin-top:8px">'
                    f'Results are flattered by survivorship bias{tips.tip(BIAS_TIP, "l")}</div>',
                    unsafe_allow_html=True)
        _run_now("Re-run now")
