"""Top-10 list cards for the Ticker Lookup tab: Steady Uptrend and Under $5 Uptrend. Each card opens its
list. Reads models/top_odds*.json, written by `python -m research.top_odds` (the bot refreshes both
once a day after the close)."""
import json
import time
from pathlib import Path

import streamlit as st

import config
import tips

MODELS = Path(__file__).resolve().parent / "models"
LISTS = {
    "steady": {"file": "top_odds.json", "title": "Steady Uptrend", "sub": "Liquid US stocks priced $10+"},
    "under5": {"file": "top_odds_under5.json", "title": "Under $5 Uptrend", "sub": "Stocks trading between $1 and $5"},
}
UP_C, DOWN_C, MUTED_C, TEXT_C = "#2ee59d", "#ff4d6d", "#a6a18c", "#f6f3e6"
HORIZONS = ["1 week", "2 weeks", "1 month"]


@st.cache_data(ttl=600, show_spinner=False)
def _load(path: str, mtime: float) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def load(key: str = "steady") -> dict | None:
    path = MODELS / LISTS[key]["file"]
    return _load(str(path), path.stat().st_mtime) if path.exists() else None


def _verdict(m: dict) -> tuple[str, str, str]:
    """(short label, long text, colour) for how the ranking did on unseen data."""
    h1 = m["methods"][m["chosen"]]["holdout"].get("1 month", {})
    if m.get("proven"):
        return ("Edge held up", f"Over 1 month the picks beat the average stock in this list by "
                f"{h1.get('hit_lift', 0) * 100:.1f} points, a small but statistically solid edge; over 1-2 weeks "
                "the edge could be luck.", UP_C)
    if m.get("beats_average"):
        return ("Small edge, could be luck", "Beat the average stock in this list on unseen data, but the edge is "
                "small enough that it could be luck. Treat it as a tilt, not a sure thing.", "#ff9f1c")
    if h1.get("hit_lift", 0) > 0 and h1.get("big_loss", 1) < 0.3:
        return ("Steadier, not proven", f"On unseen data the picks rose a bit more often than the average stock in "
                f"this list ({h1.get('hit_lift', 0) * 100:+.1f} points) and fell 5%+ less often, but gained less on "
                "average, and the edge is small enough to be luck. Not a proven edge.", "#ff9f1c")
    return ("No proven edge", "Did NOT beat simply owning the average stock in this list on unseen data. Shown "
            "for reference only.", DOWN_C)


def _money(x: float) -> str:
    return f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"


def _banner_df(m: dict, pos: float):
    """How past top-10 picks did, per holding period, with the list average and the S&P 500 fund alongside."""
    import pandas as pd
    chosen = m["methods"][m["chosen"]]
    rows = []
    for h in HORIZONS:
        s = chosen["holdout"].get(h)
        if not s:
            continue
        spy = (m.get("index") or {}).get(h) or {}
        rows.append({"Holding": h, "Picks rose %": s["hit"] * 100, "Avg stock rose %": s["u_hit"] * 100,
                     "SPY rose %": spy["hit"] * 100 if spy else None, "Edge pts": s["hit_lift"] * 100,
                     f"Picks avg on ${pos:,.0f}": s["ret"] * pos, "Avg stock $": s["u_ret"] * pos,
                     "SPY $": spy["ret"] * pos if spy else None, "Picks fell 5%+ %": s["big_loss"] * 100,
                     "SPY fell 5%+ %": spy["big_loss"] * 100 if spy else None})
    return pd.DataFrame(rows)


def _render_banner(m: dict, pos: float, key: str):
    df = _banner_df(m, pos)
    if df.empty:
        return
    sign = tips.sign_color(UP_C, DOWN_C)
    odds = lambda v: UP_C if v >= 50 else DOWN_C
    st.dataframe(tips.sortable(df, {
        "Picks rose %": "{:.0f}", "Avg stock rose %": "{:.0f}", "SPY rose %": "{:.0f}", "Edge pts": "{:+.1f}",
        f"Picks avg on ${pos:,.0f}": "{:+,.2f}", "Avg stock $": "{:+,.2f}", "SPY $": "{:+,.2f}",
        "Picks fell 5%+ %": "{:.0f}", "SPY fell 5%+ %": "{:.0f}"},
        colors={"Picks rose %": odds, "Edge pts": sign, f"Picks avg on ${pos:,.0f}": sign}),
        hide_index=True, width="stretch", key=f"top_banner_{key}")


def _picks_df(m: dict):
    """Top-10 picks: odds of rising and typical $ move per horizon. "Even" when the two disagree."""
    import pandas as pd
    rows = []
    for i, t in enumerate(m["top"], 1):
        rec = {"#": i, "Ticker": t["symbol"], "Price": t["price"], "1-mo %": t["r1m"] * 100}
        odds = t.get("odds") or {}
        for h in HORIZONS:
            o = odds.get(h)
            rec[f"{h} · up %"] = o["p_up"] * 100 if o else None
            rec[f"{h} · typical $"] = o["usd_position"] if o else None
        rows.append(rec)
    return pd.DataFrame(rows)


def _odds_color(df, h):
    """Green/red when odds and typical move agree, grey when they disagree (≈ 50/50)."""
    def style(row):
        p, usd = row.get(f"{h} · up %"), row.get(f"{h} · typical $")
        if p is None or p != p or usd is None or usd != usd:
            return ""
        up = p >= 50
        return MUTED_C if up != (usd >= 0) else (UP_C if up else DOWN_C)
    return [style(r) for _, r in df.iterrows()]


def _render_picks(m: dict, key: str):
    df = _picks_df(m)
    fmts = {"#": "{:.0f}", "Price": "${:,.2f}", "1-mo %": "{:+.1f}"}
    for h in HORIZONS:
        fmts[f"{h} · up %"] = "{:.0f}"
        fmts[f"{h} · typical $"] = "{:+,.2f}"
    sty = tips.sortable(df, fmts, colors={"1-mo %": tips.sign_color(UP_C, DOWN_C)})
    for h in HORIZONS:
        cols = [f"{h} · up %", f"{h} · typical $"]
        if cols[0] in df.columns:
            colors = _odds_color(df, h)
            sty = sty.apply(lambda col, c=colors: [f"color:{x};font-weight:600" if x else "" for x in c], subset=cols)
    sty = sty.map(lambda v: tips.TICKER_STYLE, subset=["Ticker"])
    st.dataframe(sty, hide_index=True, width="stretch", **tips.ticker_link(f"top_picks_{key}", df["Ticker"]),
                 column_config={"Ticker": st.column_config.TextColumn("Ticker", pinned=True)})


def _card(key: str, m: dict | None, is_open: bool) -> None:
    meta = LISTS[key]
    with st.container(border=True):
        if not m or not m.get("top"):
            st.markdown(f'<div class="tx-card-title">{meta["title"]}</div><div class="tx-card-note">{meta["sub"]}</div>'
                        '<div class="tx-empty" style="padding:14px">Not built yet. The bot builds it after the close.</div>',
                        unsafe_allow_html=True)
            return
        h1 = m["methods"][m["chosen"]]["holdout"].get("1 month", {})
        spy1 = (m.get("index") or {}).get("1 month", {})
        label, verdict_text, vc = _verdict(m)
        hit = h1.get("hit", 0)
        hc = UP_C if hit >= 0.5 else DOWN_C
        chips = "".join(f'<span style="padding:2px 8px;border:1px solid #2b2814;border-radius:99px;font-size:.75rem;'
                        f'color:{TEXT_C}">{t["symbol"]}</span>' for t in m["top"][:5])
        spy_txt = f" · S&amp;P 500 fund {spy1['hit'] * 100:.0f}%" if spy1 else ""
        st.markdown(
            f'<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">'
            f'<div><div class="tx-card-title" style="font-size:1.05rem">{meta["title"]}</div>'
            f'<div class="tx-card-note">{meta["sub"]} · ranked by {m["chosen_name"].lower()}</div></div>'
            f'<span style="display:inline-flex;align-items:center;gap:6px;font-size:.72rem;color:{TEXT_C};'
            f'border:1px solid {vc};border-radius:99px;padding:3px 9px;white-space:nowrap">'
            f'<i style="width:7px;height:7px;border-radius:99px;background:{vc}"></i>{label}{tips.tip(verdict_text, "r")}</span></div>'
            f'<div style="display:flex;align-items:baseline;gap:8px;margin-top:6px">'
            f'<span style="font-size:1.7rem;font-weight:700;color:{hc};font-variant-numeric:tabular-nums">{hit * 100:.0f}%</span>'
            f'<span style="font-size:.8rem;color:{MUTED_C};display:inline-flex;align-items:center">of past picks rose within a month'
            f'{tips.tip(PICKS_TIP, "l" if key == next(iter(LISTS)) else "r")}</span></div>'
            f'<div style="font-size:.78rem;color:{MUTED_C}">Average stock in this list {h1.get("u_hit", 0) * 100:.0f}%'
            f'{spy_txt} · {h1.get("big_loss", 0) * 100:.0f}% of picks fell 5%+</div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 4px">{chips}'
            f'<span style="font-size:.75rem;color:{MUTED_C};padding:2px 4px">+{max(0, len(m["top"]) - 5)} more</span></div>',
            unsafe_allow_html=True)
        if st.button("Hide list" if is_open else "View list", key=f"open_{key}", width="stretch",
                     type="primary" if is_open else "secondary"):
            st.session_state["top_list"] = None if is_open else key
            st.rerun()


def render():
    models = {k: load(k) for k in LISTS}
    st.markdown('<div class="tx-card-title" style="margin:4px 0 8px;display:flex;align-items:center">'
                f'Top 10 lists: most likely to go up{tips.tip(LISTS_TIP, "l")}</div>', unsafe_allow_html=True)
    open_key = st.session_state.get("top_list")
    cols = st.columns(len(LISTS))
    for col, key in zip(cols, LISTS):
        with col:
            _card(key, models[key], open_key == key)
    if open_key and models.get(open_key) and models[open_key].get("top"):
        st.write("")
        _render_list(open_key, models[open_key])


ANCHOR = "tx-top10"  # scroll target for the open list at the bottom of the Ticker Lookup tab


def _pick_list():
    key = st.session_state.get("top_pick_sel")
    st.session_state["top_list"] = key
    if key:
        st.session_state[tips.SCROLL_FLAG] = time.time_ns()
        st.session_state[tips.SCROLL_TARGET] = ANCHOR


def render_picker():
    """Compact side-column card: pick a Top-10 list; it opens at the bottom of the page and the page scrolls there."""
    models = {k: load(k) for k in LISTS}
    opts = [None] + [k for k in LISTS if models.get(k) and models[k].get("top")]

    def label(k):
        if k is None:
            return "Choose a list…"
        m = models[k]
        hit = m["methods"][m["chosen"]]["holdout"].get("1 month", {}).get("hit", 0)
        return f"{LISTS[k]['title']} · {hit * 100:.0f}% rose · {_verdict(m)[0]}"

    if st.session_state.get("top_pick_sel") not in opts:
        st.session_state["top_pick_sel"] = None
    with st.container(border=True):
        st.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">Top-10 lists'
                    f'{tips.tip(LISTS_TIP, "r")}</div><div class="tx-card-note">Most likely to go up, rebuilt every '
                    'evening</div>', unsafe_allow_html=True)
        st.selectbox("Top-10 list", opts, format_func=label, key="top_pick_sel", on_change=_pick_list,
                     label_visibility="collapsed")


def _close_list():
    st.session_state["top_list"] = None
    st.session_state["top_pick_sel"] = None


def render_open():
    """The list chosen in the side picker, full width at the bottom of the page."""
    key = st.session_state.get("top_list")
    m = load(key) if key in LISTS else None
    st.markdown(f'<div id="{ANCHOR}"></div>', unsafe_allow_html=True)
    if not m or not m.get("top"):
        return
    _render_list(key, m)
    st.button("Close list", key="top_close", icon=":material/close:", type="tertiary", on_click=_close_list)


def _render_list(key: str, m: dict):
    meta = LISTS[key]
    with st.container(border=True):
        st.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">{meta["title"]}: top 10'
                    f'{tips.tip(TABLE_TIP, "l")}</div>', unsafe_allow_html=True)
        pos = config.BASE_CAPITAL * 0.25
        chosen = m["methods"][m["chosen"]]
        h1 = chosen["holdout"].get("1 month", {})
        spy1 = (m.get("index") or {}).get("1 month", {})
        _, verdict, vc = _verdict(m)
        tested = m.get("universe_total", m["universe"])
        if key == "under5":
            st.markdown(
                f'<div style="display:flex;gap:8px;align-items:flex-start;padding:8px 12px;border-radius:10px;'
                f'border:1px solid {DOWN_C};color:{TEXT_C};font-size:.83rem;margin:4px 0 10px">'
                f'<i style="width:8px;height:8px;margin-top:6px;border-radius:99px;background:{DOWN_C};flex:none"></i>'
                '<span><b>Higher risk:</b> stocks under $5 swing far more, cost more to trade (0.5% round trip is '
                'already deducted), and are delisted much more often. Delisted stocks are missing from this history, '
                'so the real results would have been worse than shown.</span></div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="tx-card-note">Ranked by <b style="color:{TEXT_C}">{m["chosen_name"]}</b>, the method that '
            f'did best out of 5 tested on {tested} US stocks over 5 years (chosen on data before '
            f'{chosen["cut"]}, then checked on data after it). Prices as of {m["as_of"]}; refreshed {m["generated"][:16].replace("T", " ")}.</div>'
            f'<div style="display:flex;gap:8px;align-items:flex-start;padding:8px 12px;border-radius:10px;'
            f'border:1px solid {vc};color:{TEXT_C};font-size:.83rem;margin:4px 0 10px">'
            f'<i style="width:8px;height:8px;margin-top:6px;border-radius:99px;background:{vc};flex:none"></i>'
            f'<span><b>How these picks did on unseen data:</b> {verdict}</span></div>'
            + (f'<div style="display:flex;gap:8px;align-items:flex-start;padding:8px 12px;border-radius:10px;'
               f'border:1px solid #4cc9f0;color:{TEXT_C};font-size:.83rem;margin:0 0 10px">'
               f'<i style="width:8px;height:8px;margin-top:6px;border-radius:99px;background:#4cc9f0;flex:none"></i>'
               f'<span><b>Highest odds of all:</b> an S&amp;P 500 index fund rose in {spy1["hit"] * 100:.0f}% of months '
               f'in the same period, against {h1.get("hit", 0) * 100:.0f}% for these picks, and fell 5%+ far less often. '
               'Owning many stocks at once beats picking any 10 for the odds of not losing.</span></div>'
               if spy1 else ""),
            unsafe_allow_html=True)
        st.markdown(f'<div style="display:flex;align-items:center;font-size:.8rem;color:{TEXT_C};font-weight:600;'
                    f'margin-bottom:2px">How past top-10 picks did{tips.tip(BANNER_TIP.format(pos=pos), "l")}</div>',
                    unsafe_allow_html=True)
        _render_banner(m, pos, key)
        st.write("")

        _render_picks(m, key)
        st.caption(f"Per period: how often this stock rose (up %) on days like today in its own 5-year history, and "
                   f"its typical move on a ${pos:,.0f} position. Click a ticker to open it in the lookup above; click a column header to sort. The first table is the "
                   "honest test of the ranking itself. Historical frequencies, not predictions or advice; past "
                   "results come from stocks still listed today, which flatters them.")


# ------------------------------------------------------------------ explanations behind the i icons
LISTS_TIP = (
    "Two lists of the 10 stocks most likely to rise, rebuilt every evening. Each ranking was tested on "
    "years of past data it never saw. The badge says whether it actually beat the alternatives; **View "
    "list** shows the ten stocks and the full test.")
PICKS_TIP = (
    "**How often past picks rose:** of the stocks this ranking chose in the past, this share were higher "
    "a month later.\n"
    "Compare with the **average stock in this list** below it: the gap is what the ranking really adds. "
    "The **S&P 500 fund** is the easy alternative. **Fell 5%+** = how often a pick lost 5% or more.")
TABLE_TIP = (
    "Click a ticker to open it in the lookup; click a header to sort.\n"
    "**1-mo:** the stock's move over the past month.\n"
    "**· up %:** how often this stock rose over that period on past days like today. **· typical $:** its "
    "usual move on a sample investment. Green = both point up, red = both down, grey = they disagree "
    "(about 50/50).")
BANNER_TIP = (
    "How past top-10 picks actually did. Click a header to sort.\n"
    "**Holding:** how long each pick was kept.\n"
    "**Picks rose %:** share of picks that went up. **Avg stock rose %:** the same for any stock in the "
    "list, the bar to beat. **SPY:** the S&P 500 over the same periods. **Edge:** picks minus average "
    "stock; positive = the ranking helped.\n"
    "**Picks avg on ${pos:,.0f}:** average gain or loss on that much money. **Fell 5%+:** share that "
    "dropped 5% or more.")
