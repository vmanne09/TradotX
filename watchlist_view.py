"""This week's watchlist on the Ticker Lookup tab: best odds of rising (or the bot's buys), with the buy plan."""
import os

import pandas as pd
import streamlit as st

import tips
import weekly_watchlist as wl
from theme import ACCENT, GAIN, LOSS, MUTED, WARN

SHOW = {"Best odds": "odds", "Bot would buy": "buy"}
BOT = {"good": ("Would buy", GAIN), "warn": ("Would buy · paused", WARN), "bad": ("Avoid for now", LOSS),
       "neutral": ("Waiting", MUTED)}

INTRO_TIP = (
    "The ~800 most traded US stocks, checked every evening and again at **9:45 AM** with live prices.\n"
    "**Best odds:** the stocks most often higher after the chosen period on past days that looked like today, "
    "highest first. Only stocks with at least 150 matching past days are ranked, so a few lucky days can't top "
    "the list.\n**Bot would buy:** stocks passing every buy check (\"paused\" = it would buy, but buying is on "
    "hold while the market is shaky).\nPast frequencies, not predictions or advice.")
COLS_TIP = (
    "Click a ticker to open it; click a header to sort.\n**Up %:** how often this stock was higher after the "
    "period on days like today. **Normal %:** how often it was higher on any day. **Edge:** the difference; the "
    "bigger, the more today's setup matters.\n**Typical $:** its usual move on a ${pos:,.0f} investment. "
    "**Sample:** independent past examples behind the odds (more = sturdier).\n**Bot:** what the bot would do "
    "today. **✓:** buy checks passed.\n**Buy from / Buy to:** the price range the bot would pay. **Target:** where "
    "it takes profit. **Stop:** where it cuts the loss. **R:R:** how much it aims to win for each $1 it risks.")


@st.cache_data(show_spinner=False)
def _load(mtime: float):
    return wl.load()


def _frame(rows: list[dict], h: str) -> pd.DataFrame:
    out = []
    for r in rows:
        o = r["odds"][h]
        out.append({"Ticker": r["symbol"], "Price": r["price"], "Up %": o["p_up"] * 100, "Normal %": o["p_all"] * 100,
                    "Edge": (o["p_up"] - o["p_all"]) * 100, "Typical $": o["usd_position"],
                    "Sample": o["independent"], "Bot": BOT.get(r["tone"], BOT["neutral"])[0],
                    "✓": f"{r['passed']}/{r['n_checks']}", "Buy from": r["zone_low"], "Buy to": r["zone_high"],
                    "Target": r["target"], "Stop": r["stop"], "R:R": r["rr"]})
    return pd.DataFrame(out)


def render():
    try:
        model = _load(os.path.getmtime(wl.PATH))
    except OSError:
        model = None
    with st.container(border=True):
        head, c1, c2 = st.columns([3, 2.2, 2], vertical_alignment="center")
        if model:
            when = (f"live prices {pd.Timestamp(model['live_at']).tz_convert('America/New_York'):%a %H:%M} ET"
                    if model.get("live_at") else f"prices as of {model['as_of']}")
            note = f"{len(model['rows'])} stocks checked · {when}"
        else:
            note = "Built every weekday evening after the close."
        head.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">This week\'s watchlist'
                      f'{tips.tip(INTRO_TIP, "l")}</div><div class="tx-card-note">{note}</div>',
                      unsafe_allow_html=True)
        mode = SHOW[c1.segmented_control("Show", list(SHOW), default="Best odds", key="wl_mode",
                                         label_visibility="collapsed") or "Best odds"]
        h = c2.segmented_control("Period", list(wl.HORIZONS), default="1 week", key="wl_h",
                                 label_visibility="collapsed") or "1 week"
        if not model:
            st.markdown('<div class="tx-empty">Not built yet. The bot builds it after the close.</div>',
                        unsafe_allow_html=True)
            return
        rows = wl.ranked(model, h, mode, top=wl.TOP_N if mode == "odds" else 0)
        if not rows:
            st.markdown('<div class="tx-empty">No stock passes every buy check right now.</div>' if mode == "buy"
                        else '<div class="tx-empty">No stock has enough history to rank.</div>', unsafe_allow_html=True)
            return
        df = _frame(rows, h)
        st.markdown(f'<div style="display:flex;align-items:center;font-size:12px;color:{MUTED};margin:2px 0 4px">'
                    f'{"Top " + str(len(df)) + " by odds of rising" if mode == "odds" else str(len(df)) + " stocks the bot would buy"}'
                    f' over {h} · click a ticker to open it{tips.tip(COLS_TIP.format(pos=wl.position_usd()), "l")}'
                    '</div>', unsafe_allow_html=True)
        bot_c = {v[0]: v[1] for v in BOT.values()}
        price = "${:,.2f}"
        sty = tips.sortable(df, {"Price": price, "Up %": "{:.0f}%", "Normal %": "{:.0f}%", "Edge": "{:+.1f}",
                                 "Typical $": "{:+,.2f}", "Sample": "{:.0f}", "Buy from": price, "Buy to": price,
                                 "Target": price, "Stop": price, "R:R": "{:.1f}"},
                            colors={"Bot": lambda v: bot_c.get(v, MUTED),
                                    "Up %": lambda v: GAIN if v >= 60 else (ACCENT if v >= 55 else ""),
                                    "Edge": tips.sign_color(GAIN, LOSS), "Typical $": tips.sign_color(GAIN, LOSS)})
        sty = sty.map(lambda v: tips.TICKER_STYLE, subset=["Ticker"])
        st.dataframe(sty, hide_index=True, width="stretch", height=min(36 * (len(df) + 1) + 4, 560),
                     column_config={"Ticker": st.column_config.TextColumn("Ticker", pinned=True)},
                     **tips.ticker_link("wl_table", df["Ticker"]))
        st.caption("Past frequencies, not predictions or investment advice. Odds come from yesterday's close; the bot "
                   "status and buy plan are refreshed with live prices at 9:45 AM.")
