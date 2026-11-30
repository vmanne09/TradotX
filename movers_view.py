"""Under-$10 movers card (Ticker Lookup tab): today's busiest low-priced gainers scored on the bot's entry checks."""
import pandas as pd
import streamlit as st
from alpaca.data.historical.screener import ScreenerClient

import config
import movers
import tips
from portfolio_view import GAIN, LOSS, MUTED, TEXT

PASS_C = "#0ca30c"
LONG = {short: name for name, short in movers.SHORT.items()}
MIN_OPTS = {"Any": 0, "2 ✓": 2, "3 ✓": 3, "4 ✓": 4}

INTRO_TIP = ("**Where the names come from:** Alpaca's top 50 gainers today plus the 100 most active stocks by "
             "volume and by number of trades.\n**Filters:** price ${lo:g}–${hi:g}, up on the day, at least {vol} "
             "shares traded.\n**Makes the list:** you choose. **Must pass** = checks that have to be ✓; "
             "**At least** = how many of the 4 must be ✓ in total (default: Uptrend + 3 of 4). Changing the "
             "filters re-filters the latest scan instantly. Most ticks sort first, then the busiest.\n"
             "**Data:** split-adjusted, all-exchange daily bars, about 16 minutes delayed (free data plan). "
             "Rescanned every {mins:g} minutes.")
TICKS_TIP = ("Ticks in order: **RSI band** · **Volume** (RVOL above the regime's minimum) · **RSI up** (RSI rising "
             "today) · **Uptrend** (price and 20-day average above the 50-day). Click any column header to sort; click again to reverse.")
RISK_NOTE = ("Display only, the bot doesn't trade this list. Low-priced movers are the riskiest corner of the market: in "
             "TradotX's spike study of 1,168 similar jumps, the median trade at the bot's levels lost about 9% and 60% "
             "hit the stop. Not investment advice.")


@st.cache_resource(show_spinner=False)
def _screener() -> ScreenerClient:
    return ScreenerClient(config.DATA_API_KEY, config.DATA_SECRET_KEY)


@st.cache_data(ttl=config.MOVERS_REFRESH_SEC, show_spinner=False)
def _scan(_data_client) -> dict:
    return movers.scan(_screener(), _data_client)


def _vol(x: float) -> str:
    return f"{x / 1e9:.1f}B" if x >= 1e9 else f"{x / 1e6:.1f}M" if x >= 1e6 else f"{x / 1e3:.0f}K"


TICK_COLS = {"RSI in buy band": "Band", "Volume participation": "Vol", "RSI turning up": "Up", "Uptrend": "Trend"}


def table_frame(rows: list[dict]) -> pd.DataFrame:
    """Numeric columns stay numeric so header-click sorting is by value, not by text."""
    out = []
    for r in rows:
        rec = {"Ticker": r["symbol"], "Price": r["price"], "Day %": r["change"] * 100, "Volume": r["volume"],
               "RVOL": r["rvol"], "RSI": r["rsi"], "Day low": r["day_low"], "Day high": r["day_high"],
               "Ticks": r["passed"]}
        rec.update({TICK_COLS[n]: "✓" if ok else "✗" for n, ok, _ in r["checks"]})
        out.append(rec)
    return pd.DataFrame(out)


def _tick_color(v):
    return f"color:{PASS_C};font-weight:700" if v == "✓" else f"color:{LOSS};font-weight:700"


def render_table(rows: list[dict]):
    df = table_frame(rows)
    styled = df.style.map(_tick_color, subset=list(TICK_COLS.values())).map(
        lambda v: f"color:{GAIN}", subset=["Day %"])
    num = st.column_config.NumberColumn
    st.dataframe(styled, hide_index=True, width="stretch", key="movers_table", column_config={
        "Ticker": st.column_config.TextColumn("Ticker", pinned=True),
        "Price": num("Price", format="$%.2f"),
        "Day %": num("Day %", format="%+.1f%%", help="Change vs yesterday's close"),
        "Volume": num("Volume", format="compact", help="Shares traded today"),
        "RVOL": num("RVOL", format="%.1f×", help="Today's volume ÷ its 20-day average"),
        "RSI": num("RSI", format="%.0f"),
        "Day low": num("Day low", format="$%.2f"),
        "Day high": num("Day high", format="$%.2f"),
        "Ticks": num("Ticks", format="%d ✓", help="How many of the 4 entry checks pass"),
        "Band": st.column_config.TextColumn("Band", help="RSI in buy band", width="small"),
        "Vol": st.column_config.TextColumn("Vol", help="Volume participation", width="small"),
        "Up": st.column_config.TextColumn("Up", help="RSI turning up", width="small"),
        "Trend": st.column_config.TextColumn("Trend", help="Uptrend: price and 20-day avg above the 50-day",
                                             width="small"),
    })


def _open_pick():
    pick = st.session_state.get("movers_pick")
    if pick:
        st.session_state["lookup_symbol"] = pick
    st.session_state["movers_pick"] = None


def _refresh():
    _scan.clear()


def render(data_client):
    with st.container(border=True):
        head, ctl = st.columns([4, 1], vertical_alignment="center")
        intro = INTRO_TIP.format(lo=config.MOVERS_MIN_PRICE, hi=config.MOVERS_MAX_PRICE,
                                 vol=_vol(config.MOVERS_MIN_VOLUME), mins=config.MOVERS_REFRESH_SEC / 60)
        try:
            with st.spinner("Scanning today's movers…"):
                res = _scan(data_client)
        except Exception as exc:
            head.markdown(f'<div class="tx-card-title" style="display:flex;align-items:center">Under-'
                          f'${config.MOVERS_MAX_PRICE:g} movers · day-trade watch{tips.tip(intro, "l")}</div>',
                          unsafe_allow_html=True)
            st.warning(f"Couldn't scan movers: {exc}")
            return
        rows = res["rows"]
        f1, f2 = st.columns([3, 2], vertical_alignment="bottom")
        picked = f1.pills("Must pass", [movers.SHORT[c] for c in movers.CHECKS], selection_mode="multi",
                          default=[movers.SHORT[movers.REQUIRED]], key="movers_must",
                          help="Only tickers where every selected check is ✓. Select none to skip this rule.")
        least = f2.segmented_control("At least", list(MIN_OPTS), default=f"{movers.MIN_TICKS} ✓",
                                     key="movers_least", help="Minimum number of the 4 checks that must be ✓.")
        required = [LONG[p] for p in (picked or [])]
        min_ticks = MIN_OPTS.get(least or "Any", 0)
        qual = movers.select(rows, required, min_ticks)
        full = sum(1 for r in qual if r["passed"] == 4)
        rule = " + ".join(movers.SHORT[c] for c in required) or "no specific check"
        rule += f", {min_ticks}+ of 4 ✓" if min_ticks else ""
        try:
            upd = pd.Timestamp(res["updated"]).tz_convert("America/New_York").strftime("%H:%M ET")
        except Exception:
            upd = "—"
        head.markdown(
            f'<div class="tx-card-title" style="display:flex;align-items:center">Under-${config.MOVERS_MAX_PRICE:g} '
            f'movers · day-trade watch{tips.tip(intro, "l")}</div>'
            f'<div class="tx-card-note">{len(qual)} match ({full} with 4 ✓) out of {len(rows)} under-'
            f'${config.MOVERS_MAX_PRICE:g} gainers with {_vol(config.MOVERS_MIN_VOLUME)}+ shares · '
            f'{res["scanned"]} names checked · screener {upd}</div>', unsafe_allow_html=True)
        ctl.button("Rescan", key="movers_refresh", on_click=_refresh, type="tertiary", width="stretch")

        shown = qual
        if not shown:
            why = ""
            if rows and required:
                fails = {c: sum(1 for r in rows if not dict((n, ok) for n, ok, _ in r["checks"])[c]) for c in required}
                worst = max(fails, key=fails.get)
                why = (f" <b>{movers.SHORT[worst]}</b> fails on {fails[worst]} of the {len(rows)} under-"
                       f"${config.MOVERS_MAX_PRICE:g} gainers. Loosen the filters above to see more.")
            st.markdown(f'<div class="tx-empty">No under-${config.MOVERS_MAX_PRICE:g} mover matches '
                        f'({rule}) right now.{why} The scan refreshes every '
                        f'{config.MOVERS_REFRESH_SEC / 60:g} minutes.</div>', unsafe_allow_html=True)
        else:
            st.markdown(f'<div style="display:flex;align-items:center;font-size:12px;color:{MUTED};margin:2px 0 4px">'
                        f'Matching: {rule} · click a column header to sort{tips.tip(TICKS_TIP, "l")}</div>', unsafe_allow_html=True)
            render_table(shown)
            st.pills("Open in lookup", [r["symbol"] for r in shown[:20]], key="movers_pick",
                     label_visibility="collapsed", on_change=_open_pick)
        st.caption(RISK_NOTE)
